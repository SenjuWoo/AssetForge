# Decisions

Choices that outlive one release, by subject, each with its reason. A decision holds because its reason
holds, not because it is written here: when the reason is gone, or a better way is proven, change the
code and this file together. Dated history is in Git and `CHANGELOG.md`.

## Nothing here may cap a newer model

- **A limit is a fact or a setting.** A number in the code that refuses work is either a fact of a
  format, an engine or arithmetic, with the reason beside it (an 8-bit palette has 256 entries, Jolt
  takes 255 hull points, a Direct3D 12 texture is at most 16384 px), or a default the caller can raise
  (`ASSETFORGE_IMAGE_MEMORY_GB`, `ASSETFORGE_SDF_MAX_CELLS`, `ASSETFORGE_TEARDOWN_MAX_MB`, `timeout`).
  "That is probably enough" is not a reason. (0.31.0)
- **The installed tool says what it can do.** Model names, variants and their defaults are asked of
  comfy-forge and Kimodo at run time. A recipe does not list them, so a model they gain works the same
  day, and `comfy-workflow` runs any ComfyUI workflow without a line about its model. (0.31.0)
- **What no recipe covers is still a job.** `blender-script` runs the caller's own Blender Python with a
  record, checks, a look and an export. A recipe is a shortcut for known work, not the boundary of what
  AssetForge can make. (0.31.0)
- **Whoever can judge may judge.** `look` turns a result into pictures; `review` records a verdict with
  the judge's name, what they saw and the SHA-256 of the files. A person or a model may answer. The
  record shows which, a measured result cannot be overruled, and a changed file opens the check again.
  Until 0.30 only a person could close a visual check. (0.31.0)
- **Scores and rejections expire.** `QUALITY.md` holds only what the current version's own runs showed;
  the upstream ledger names what reopens each "no"; `STATE.md` records why a route failed, not that it
  must never be tried. (0.31.0)

## Contract

- **Exit codes are 0, 2, 3, 4, 5, 6.** 5 means the work finished and a check failed.
- **`--json` is one document on stdout, stderr empty**, on success and on failure. A report command that
  finds a problem prints its report and exits 5.
- **Evidence tiers stay separate**: structure, official glTF conformance, export packaging, engine
  import, looks. `WARNING` and `NOT_TESTED` are never reported as passed.
- **Listings stay small** (under 8 KB, `--full` for everything), because an agent pays for every byte.
- **Core has no hard dependency.** Python 3.11 or later and the standard library; Pillow and numpy are
  the optional `images` extra.

## Other people's tools

- **Detected and called, never installed or changed.** Setup commands (`audio-setup`, `motion-setup`,
  `tool-setup`) are the exception and run only when asked, with pinned, SHA-256 checked downloads.
- **A set variable is a decision.** A wrong `BLENDER_EXE` or `COMFYUI_URL` makes the tool unavailable and
  is named; it is not bypassed in favour of another install.
- **A provider needs a recipe it serves.** A library inside an engine (Jolt, Recast, FastNoiseLite) counts
  when a headless engine run can turn it into evidence.
- **Generation belongs to comfy-forge** (images, music, image to 3D). AssetForge may start its backend for
  one job and stop it afterwards.
- **Live-editor MCP servers are reported, not driven**: an open editor's state is the user's.
- **One GPU lock for every generator**, across processes. The waiting job names the holder.
  `ASSETFORGE_GPU_LOCK` gives a second card, or a test run, its own.
- **Foreign interpreters start clean** (no inherited `PYTHONPATH`, `-I`), and child processes die with
  their job.

## Scripts

- **Code reaches Blender only by the caller's own hand**: `--input script=FILE`, or the
  `assetforge_blender_script` MCP tool, which is marked destructive so a host can ask first. No recipe
  file can carry or name a script, and the general `run_recipe` tool refuses this one.
  `ASSETFORGE_ALLOW_SCRIPTS=0` switches it off for a machine. A script has the rights of the user who
  runs it; Blender is not a sandbox. (0.31.0; before that AssetForge ran no caller code)

## Meshes, motion and pictures

- **Web and engine files are different outputs.** `glb-web` compresses for browsers with gltfpack;
  `glb-optimize` never compresses, because Godot refuses meshopt files.
- **Budgets are defaults.** Only Roblox's 20,000 triangles for one mesh is a published limit; `tris`,
  `texture` and `budget=full` override every other number.
- **Lattice regions are one vocabulary** for 3D and 2D. Depth pushes lean to the front, because a
  symmetric scale grows a hump on the back.
- **Jiggle is baked to keys**, so it plays in every engine without an add-on.
- **Retargeting aligns the rest poses first and repairs limb matches by structure**; names alone mapped
  thighs to shins.
- **Terrain heights are sampled per pixel**, never from Godot's 8-bit noise image.
- **`image-edit` is honest image to image** with a mask measured on the final picture. An instruction-edit
  model is used by naming it in `model`.

## Scope

- **Asset video stays, editorial video does not.** Loops, exact lengths, timecode and atlas frames are
  here; captions, reframing and platform loudness are in the sibling Video-Forge.

## Releases

- **Release bytes come from the tag**, built twice, with checksums, a manifest, a receipt and an
  attestation. The release body is the changelog entry.
- **`main` refuses force-pushes, `v*` tags cannot move.** The release workflow refuses a tag whose commit
  did not pass CI.
- **Node tools are pinned by lock file.** A pin moves after a real run on the new version, together with
  `tested` in `upstreams.json`.
