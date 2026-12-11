"""Test fixture (runs inside Blender): a dense UV sphere with two shape keys and an action
driving them, exported as GLB. Used by tests/test_lessons_0200.py.

blender -b --python make_morph_glb.py -- OUT.glb [SEGMENTS]
"""
import math
import sys

import bpy

argv = sys.argv[sys.argv.index("--") + 1:]
out = argv[0]
segments = int(argv[1]) if len(argv) > 1 else 96
bpy.ops.wm.read_homefile(use_empty=True, use_factory_startup=True)
bpy.ops.mesh.primitive_uv_sphere_add(segments=segments, ring_count=segments // 2, radius=0.5)
ob = bpy.context.object
ob.name = "Blob"
ob.shape_key_add(name="Basis")
swell = ob.shape_key_add(name="Swell", from_mix=False)
for v in swell.data:
    v.co = v.co * 1.25
lean = ob.shape_key_add(name="Lean", from_mix=False)
for v in lean.data:
    v.co.x += 0.3 * max(v.co.z, 0.0)
key = ob.data.shape_keys
scene = bpy.context.scene
scene.frame_start, scene.frame_end = 1, 24
for frame, a, b in ((1, 0.0, 0.0), (12, 1.0, 0.5), (24, 0.0, 0.0)):
    key.key_blocks["Swell"].value = a
    key.key_blocks["Lean"].value = b
    key.key_blocks["Swell"].keyframe_insert("value", frame=frame)
    key.key_blocks["Lean"].keyframe_insert("value", frame=frame)
key.animation_data.action.name = "Pulse"
bpy.ops.export_scene.gltf(filepath=out, export_format="GLB", export_morph=True, export_animations=True)
print("MORPH_FIXTURE", len(ob.data.polygons), math.pi)
