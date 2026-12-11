"""Test fixture (runs inside Blender): a .blend whose look lives in a procedural graph (noise
driving base colour and roughness, a coat weight, a little emission) on a dense sphere with a
shape key and the action driving it. Used by tests/test_lessons_0200.py.

blender -b --python make_bake_blend.py -- OUT.blend
"""
import sys

import bpy

out = sys.argv[sys.argv.index("--") + 1]
bpy.ops.wm.read_homefile(use_empty=True, use_factory_startup=True)
bpy.ops.mesh.primitive_uv_sphere_add(segments=64, ring_count=32, radius=0.5)
ob = bpy.context.object
ob.name = "Orb"
mat = bpy.data.materials.new("Skin")
mat.use_nodes = True
tree = mat.node_tree
bsdf = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
noise = tree.nodes.new("ShaderNodeTexNoise")
noise.inputs["Scale"].default_value = 8.0
ramp = tree.nodes.new("ShaderNodeValToRGB")
ramp.color_ramp.elements[0].color = (0.6, 0.05, 0.05, 1.0)
ramp.color_ramp.elements[1].color = (0.95, 0.8, 0.6, 1.0)
tree.links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
tree.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
tree.links.new(noise.outputs["Fac"], bsdf.inputs["Roughness"])
bsdf.inputs["Coat Weight"].default_value = 0.6
bsdf.inputs["Emission Color"].default_value = (0.2, 0.6, 1.0, 1.0)
bsdf.inputs["Emission Strength"].default_value = 0.5
ob.data.materials.append(mat)
ob.shape_key_add(name="Basis")
swell = ob.shape_key_add(name="Swell", from_mix=False)
for v in swell.data:
    v.co = v.co * 1.2
key = ob.data.shape_keys
for frame, value in ((1, 0.0), (12, 1.0), (24, 0.0)):
    key.key_blocks["Swell"].value = value
    key.key_blocks["Swell"].keyframe_insert("value", frame=frame)
key.animation_data.action.name = "Breathe"
bpy.ops.wm.save_as_mainfile(filepath=out, compress=True)
print("BAKE_FIXTURE ok")
