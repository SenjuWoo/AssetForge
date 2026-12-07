# Finishing and repairing a picture

Notes from finished projects that mixed hand-drawn, generated and repaired pixels in one picture.

## One finishing pass

`assetforge run image-finish --input picture.png` applies an unsharp mask (radius 1.1 px, amount 0.32) and a gentle
S-curve, so regions made by different hands share one sharpness and one tone. Run it last, once, over the whole
picture.

## Prompt edits

`assetforge run image-edit --input picture.png --set "prompt=..." --set creativity=0.4` reworks a picture by
prompt through comfy-forge (img2img at native size; see `docs/RECIPES.md`). Use it after `image-lattice` when the
warp stretched shading that needs repainting, or standalone for outfit/pose/background changes. It is generative:
at high creativity it can drift identity and line work, so the recorded before/after comparison is the gate —
inspect it, then re-run with `visual_review=approved` to record the approval.

The same pass inside GIMP, through gimp-mcp (`assetforge gimp-mcp` serves its tools with GIMP running headless): add
`gegl:unsharp-mask` as a live filter (`std-dev` 1.1, `scale` 0.32), merge it, then apply a value curve through
`0,0 / .25,.235 / .75,.765 / 1,1`. In GIMP 3.2's Python API that is:

```python
from gi.repository import Gimp, Gio
img = Gimp.file_load(Gimp.RunMode.NONINTERACTIVE, Gio.File.new_for_path(src))
layer = img.get_layers()[0]
f = Gimp.DrawableFilter.new(layer, "gegl:unsharp-mask", "finish")   # any GEGL operation by name
cfg = f.get_config(); cfg.set_property("std-dev", 1.1); cfg.set_property("scale", 0.32)
layer.append_filter(f); layer.merge_filters()                        # live until merged
layer.curves_spline(Gimp.HistogramChannel.VALUE, [0, 0, .25, .235, .75, .765, 1, 1])
Gimp.file_save(Gimp.RunMode.NONINTERACTIVE, img, Gio.File.new_for_path(dst), None)
img.delete()                                                          # GIMP keeps images open otherwise
```

A curves grade of one region (water, sky) through a mask is the other job GIMP does well here.

## Repairs that worked before reaching for a model

- **Low-frequency harmonize across a seam.** Blur both sides heavily, take the ratio, and ramp the correction over a
  few hundred pixels. Protect line art with a mask built from its own value, saturation and hue. A generic mask such
  as "keep pale pixels" can protect the whole region and leave the pass doing nothing.
- **Unify a material's colour.** In LAB, pull a/b of the material toward a reference patch's mean, weighted by
  distance from the reference.
- **Restore grain in repainted areas.** Tile the high-pass of a real patch of the same material into smooth regions,
  scaled by `1 - own_energy / reference_energy`.
- **Erase before repainting.** Copy material from the same rows a little further along. Telea inpainting pulls in
  the neighbouring colour, so beside water it fills with blue.
