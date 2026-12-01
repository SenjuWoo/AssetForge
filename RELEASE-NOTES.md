# AssetForge 0.9.3 — mesh-gameready keeps UV-seamed meshes closed

A fix release for one recipe. `mesh-gameready` no longer tears a textured mesh into shards when it collapses it to the triangle budget.

## Fixed

- A textured GLB has its vertices split along every UV seam — that is how glTF stores a texture, and Blender's importer keeps the splits. When `mesh-gameready` collapsed such a mesh it moved each side of a seam independently, so the surface cracked open and rendered as shattered shards: 460 open edges in a local reproduction, 9,186 in the field report that prompted this release.
- The recipe now welds coincident vertices at 1e-4 before the collapse. Blender keeps UVs per loop, so every loop keeps its own UV and the seam stays where it belongs while the crack does not. The reproduction's output went from 460 open edges to 0.

## Verified

Windows 11, Python 3.14, Blender 5.3.0: the reproduction (a closed, UV-seamed icosphere collapsed to 1,500 triangles) writes a closed surface after the fix. The new test `test_collapse_keeps_a_uv_seamed_mesh_closed` fails on 0.9.2 with 460 open edges and passes on 0.9.3 with 0. The full local suite passes (382 tests, 3 skipped — the Godot engine tests and one symlink test skip on this host).

## Not verified

The exact Pixal3D 700k source mesh from the field report was not re-run; the fix was proven on an equivalent UV-seamed closed mesh. No other recipe changed.
