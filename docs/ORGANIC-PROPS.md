# Organic hero assets

A route for soft, organic hero props (a creature, a growth, a sealed pod that
opens) from a JSON field to a game GLB with baked maps and working morphs, and
the patterns that made such props read well.

## Quality bar

One reference build went through this whole route: a procedural organic portal
with a measured outline, displacement detail, mask-layered skin, 11 shape keys
on one seamless 96-frame loop, and a decimated game GLB with baked maps and the
loop as one clip. The operator scored it **8.5/10**, with all 18 automated
checks passing on the same build. An earlier build of the same subject without
measured profiles, masks or baked maps was scored **6/10**, and **6.8/10** after
a reveal-state rework, with named gaps: hard intersections up close, plain
detail at full-mound distance, a subtle seam glow in stills. Treat 8.5 as the
bar for this kind of asset and those gaps as the list to check.

## The route

```text
assetforge measure-profile reference.png --scale 0.0034 --rows 300:615 --out outline.json
assetforge run organic-hero --input creature.json --set tier=preview --set expect_genus=0
assetforge run organic-hero --input creature.json --set expect_genus=0
assetforge fidelity <asset>/outputs/creature-baked.glb --profile outline.json --overlay fid.png
```

1. **Measure, do not guess.** `measure-profile` turns the reference photo into
   half widths per height. Put the rows into a `profile` node; build rings,
   rolls and folds off the same outline so every feature lines up with it.
2. **Detail in the field.** `noise` (fbm) on the surface, `wedge` creases,
   `rings` that follow the outline. A `mask` on any node becomes a vertex
   attribute (skin, rim, wet zone) for the material.
3. **Material from masks.** The document's `material` block builds one
   Principled graph: base colour, roughness, subsurface, coat and emission per
   mask layer, plus a noise bump.
4. **Iterate cheap.** `tier=preview` doubles the voxel (8x fewer cells) and
   renders 400 px / 16-sample clay views with no STL. Judge the contact sheet,
   then run the final tier once. `RENDER-EXPOSURE` flags previews that are too
   dark or clipped before you judge form from them.
5. **Bake.** `organic-hero` bakes the material (2048 by default) onto a copy
   decimated to `bake_tris` (100,000): normal, base colour, roughness, coat and
   emission maps. Subsurface has no glTF map and is reported in `EXPORT-LOSS`.
6. **Motion.** Add shape keys and their action in the `.blend` (by hand or a
   project script), then run `blender-flatten --set bake=2048` on it: the keys
   are rebuilt on the baked copy and exported with their animation
   (`anim_mode=scene` writes the whole timeline as one clip). `GLB-017` proves
   the morphs arrived; `GLB-018` warns about a clip that never changes.
7. **Gate the shape.** `expect_genus` fails a surface with an unintended
   tunnel (a ridge arching over a hollow renders as a see-through hole, and no
   other check sees it). `fidelity` gives the silhouette IoU against the
   measured outline (0.80 passes).

## Patterns that read well

- **Reveal state as the basis.** Make the basis shape the disguised, closed
  state (a sealed seam, lips flattened and sunk into the surface, a hood laid
  flat) and the reveal key the honest open geometry. A closed form that reads
  as a solid object makes the opening the moment of surprise. It transfers to
  any "it is secretly a ..." prop: an egg that hatches, a rock that opens an
  eye, a bud that blooms.
- **Anticipation timing.** Hold closed for about 22 frames while an emissive
  seam brightens, snap open in about 8, hold, then re-seal with a second flare.
- **Anchor detail in the surface.** Place ribs and nodules from the surface
  profile, not from guessed coordinates. Start tendrils and roots inside the
  volume (about 0.9x the radius, behind the front face) so they grow out of
  it; a tube that starts on the surface reads as something lying on top.
- **Blend intersections.** A part that meets the body as a clean cut looks
  assembled up close. Smooth-union it (`k`) into the body, or add a fillet.
- **Light for the material.** A large soft key, a long thin strip light for
  wet highlights, a rim and a low fill. Keep the lit median near 125-160 with
  no clipping.
- **Preview at the deformation limits.** A rest-pose render cannot show what
  motion does to the shape. `mesh-jiggle` previews the frames where its
  secondary bones swing furthest; for morphs, render the most-open key too.
  When a change does not show up in the engine, isolate the asset, the
  runtime parameters and any other system driving the same bones before
  reshaping again.
