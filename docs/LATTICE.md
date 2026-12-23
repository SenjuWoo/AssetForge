# Lattice reshaping: 3D models, Grease Pencil and flat pictures

Blender's **Lattice modifier** deforms geometry through a cage of control
points. Add a lattice object that covers the mesh, move its points, attach it
with a Lattice modifier, and every vertex inside the cage follows the cage
through B-spline interpolation — smoothly, at any cage resolution, and
non-destructively: the original mesh is untouched and the deformation stays
editable by moving points again. Half in geometry and half in rigging, it is
the standard way to make a posed or T-posed body thicker, narrower or deeper
in one region without sculpting.

AssetForge automates the repetitive part — sizing the cage, choosing the
points to move, and placing the modifier correctly — in two recipes that share
one region vocabulary (`assetforge/lattice.py`):

| Region | What it moves | Default |
| --- | --- | --- |
| `hips` | width at hip height (and a little depth) | +30% mesh / +14% picture |
| `thighs` | width through the thighs | +24% / +16% |
| `chest` | width and front-back depth at chest height, pushed mostly forward | +17% x, ~+21% depth / +12% |
| `waist` | a cinch: *narrower* at the waist | −12% / −8% |
| `belly` | width and depth at stomach height | +14% / +10% |
| `glutes` | depth at hip height | +8% x, +32% depth / +12% |
| `hourglass` | hips + thighs + a slight waist cinch | the three above composed |
| `custom` | one band at your `center=` | +20% / +14% |

Two older region names from before 0.19 are still accepted as aliases (see `REGION_ALIASES` in `lattice.py`).

Fractions are of the subject (bounds height for models, picture height for
images), so a preset drawn for one character lands in the same place on
another. `amount=` overrides the horizontal percent (each band keeps its
share: in `hourglass`, thighs take 0.8× and the waist cinch −0.3×), `depth=`
overrides the front-to-back percent, and `falloff=` scales every band's
height (30–300%).

**Anchoring to bones (`anchor=bones`, models only).** Height fractions
assume standing, normally-proportioned figures. A VRoid/VRM character
(huge head, short legs) or a chibi breaks them, so `anchor=bones` takes the
primary band's centre — and with it every band's height offset — from the
skeleton itself: the `hips`/`chest`/`upperLeg`… bone of the target's
armature (VRM humanoid names first, then Rigify `DEF-spine…`, then Daz
names; the report names the bone used). If no candidate bone exists the run
fails naming what it tried; use `anchor=fractions` or an explicit
`center=` there.

## `mesh-lattice` (3D and Grease Pencil)

```bash
assetforge run mesh-lattice --input character.blend --set region=hourglass
assetforge run mesh-lattice --input character.blend --set region=chest --set amount=35
assetforge run mesh-lattice --input character.blend --set region=hips --set export_glb=true
```

- **Targets.** By default every visible mesh with an Armature modifier —
  body *and* clothing, so cloth follows skin instead of the skin poking
  through — plus visible Grease Pencil stroke objects. Rig widgets
  (`WGT-*`, `cs_*`), viewport-hidden objects and unrigged meshes are skipped
  and named in the report. `objects=A,B,C` overrides the choice exactly.
- **Modifier order.** The Lattice modifier is inserted *before* the first
  Armature modifier (first overall when there is none), so it shapes the
  rest pose and the rig then poses the shaped body. Grease Pencil objects
  take Blender's dedicated `GREASE_PENCIL_LATTICE` modifier instead — the
  same cage, applied to stroke points; stroke *appearance* (thickness)
  does not scale with the cage, which is Blender's own behavior.
- **Output.** A copy `.blend` with the `AF_Lattice` cage live and editable
  (the source is never modified), front-ortho and three-quarter
  before/after renders with a comparison picture, and a JSON report
  (targets, skipped objects with reasons, measured band width before/after).
  `export_glb=true` also writes a GLB with the cage baked in.
- **Facing.** Depth bands push mostly toward the front of the body (front
  carries ~1.55×, back ~0.35×, blended across the spine) so `chest` grows
  forward instead of into a back hump. `front=auto` assumes Blender's usual `-y`;
  set `front=+y` for a character facing the other way.
- **Chain runs** to compose: feed a `mesh-lattice` output blend back in
  with the next region (`--input <previous>-lattice.blend`).

### Blender 5.x API notes (measured, not guessed)

- Lattice resolution is `points_u/v/w`; deformed positions are written to
  `co_deform` (`co` is read-only); interpolation enums are `KEY_BSPLINE` etc.
- There is no `bpy.ops.object.lattice_add` write path to rely on; the cage
  is built from `bpy.data.lattices.new` + an object.
- A lattice modifier alone cannot change stroke thickness, particle hair
  roots, or geometry-nodes instances spawned *after* it in the stack. Such
  systems are reported as skipped/failed targets rather than silently left
  behind — check the report's `skipped`/`failed` lists on hair-heavy rigs.

## `image-lattice` (flat pictures)

```bash
assetforge run image-lattice --input character.png --set region=hourglass
assetforge run image-lattice --input character.png --set region=custom --set center=0.47,0.62 --set amount=25
```

The same idea flattened: a cubic B-spline control cage covers the picture,
its points are displaced by the region bands, and the picture is
inverse-mapped through the cage (fixed-point inversion, then per-pixel
Catmull-Rom bicubic sampling). The bicubic sampler needs numpy (part of the
optional `images` extra); without it, a supersampled Pillow mesh warp is
the fallback — measured to comb hard ink edges at quad seams, which is why
it is not the primary path. Size and alpha are preserved (alpha is
premultiplied through the warp so transparent edges do not bleed colour). Bands are
image fractions from the top, assuming a roughly full-body, front-facing
subject; pose-heavy art wants `region=custom` with an explicit `center=`.

Evidence is measured, not eyeballed by the tool: each band reports the
subject's extent (pixels from the border colour) inside the band before and
after, as `LATTICE-2D`. The picture itself is `LATTICE-VISUAL` `NOT_TESTED`
until someone looks at the comparison preview and records it with
`assetforge review`, the same rule as every other visual recipe here.

## Limits, stated plainly

- Bands are height fractions of one standing figure (or bone positions with
  `anchor=bones`). A seated pose, a bent spine or a close-up crop needs
  `custom`, and very large amounts will fold the cage (B-spline overshoot)
  — the before/after renders exist so you see that before shipping.
- In 3D the cage is axis-aligned and Z-up; characters modelled lying down
  or rotated need their rest pose straightened first.
- Clothing that is hidden in the viewport (alternate outfits) is skipped by
  the auto target rule; name it in `objects=` if it should follow.

## Secondary motion (`mesh-jiggle`)

Reshaping changes the rest pose; jiggle animates it. `mesh-jiggle` adds a
secondary bone under each driver bone and **bakes** a spring simulation to
rotation keys, driven by the character's existing animation — chest, hair
strands and skirts follow through and lag behind the body, with no addon needed at
runtime (the keys travel with the file and export with the GLB).

```bash
assetforge run mesh-jiggle --input character.blend --set regions=chest
assetforge run mesh-jiggle --input character.blend --set regions=hair,skirt --set stiffness=45 --set damping=18
assetforge run mesh-jiggle --input character.blend --set bones=spine,chest
```

- **Drivers** are found by name (the usual chest and pectoral bone names for chest;
  hair/skirt chain roots, with `braid` counted as hair — back-hair meshes
  are commonly weighted to `Braid.*` chains, verified on a real
  character's `HairTails`), or named exactly with `bones=`. Hair/skirt also keep
  matched bones whose name stem differs from their parent's (e.g.
  `HairLongB.*` under `HairLongRoot`): those are distinct visible locks
  and get their own spring stage, instead of swinging rigidly with the
  root mass.
- **Chest** secondaries are split left/right and carry painted weights taken
  from each vertex's existing weight on the driver bone's whole chain
  (scaled to `amplitude=`, default 65%; the rest of its weights scale down
  to compensate). Every clothing layer over the same skin therefore takes
  the identical secondary share and moves as one piece — point-proximity
  painting instead gave each layer a different share and sheared them into
  each other at swing peaks (found on a real character test). Proximity
  is only the fallback when a mesh has no vertex group naming the driver
  chain. One driver system per side is used (Rigify carries both its DEF-
  chest bones and the original ones; painting both splits weights by processing
  order and the springs fight). The spring damps velocity *relative* to the
  rigid-follow point — damping absolute velocity lags the chest behind fast
  torso motion instead of following it — and swing is clamped to 46° from
  the rigid direction.
- **Hair/skirt** secondaries are inserted between the root bone and its
  children, so the whole strand swings from its root, and verts near the
  strand chain also take a painted secondary share (proximity to the chain
  polyline, existing weights scaled down to compensate) — back hair that
  artists skin rigidly to spine bones therefore swings too instead of
  staying glued to the torso. Painting falloff is local to the root bone
  (capped at 0.10 m), every vertex's total secondary share across all
  strands is capped at `amplitude=`, and spine-weighted painting only
  applies on meshes that already participate in the chain's skinning —
  temple skin on the body mesh is dominantly spine-weighted too, and
  painting it made the face ride the hair springs.
- **Spring**: stiffness (1/s², default 90 ≈ firm, 25 ≈ floppy; hair runs
  at 0.45× and skirts at 0.6× that, so locks lag visibly where chest mass
  would track rigidly), damping as a fraction of critical (default 0.25 =
  lively overshoot), optional gravity sag. The bake runs over the armature
  action's frame range (`frames=` overrides) at 8 substeps per frame.
- Output is a copy `.blend` (source untouched), motion-strip previews at
  frames across the range, and a report (drivers, secondaries, keys baked,
  largest applied angle). `JIGGLE-VISUAL` stays `NOT_TESTED` until the
  strip has been looked at and `assetforge review` records it. A still strip
  proves that keys exist, not that the motion feels right.
- A character with no animation bakes rest keys (the spring has nothing to
  chase); animate first, jiggle second.
