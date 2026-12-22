"""Clay renders for form review: matte grey material, three area lights, Cycles on the GPU.

Used by sdf-sculpt (previews) and blender-clay-sheet. A clay pass shows the
shape alone, which is what a sculpt is judged on before any material work.
"""
from __future__ import annotations

import math
import os

import bpy
from mathutils import Vector

VIEWS = {
    # name: (azimuth degrees from the front, elevation degrees)
    "front": (0.0, 4.0),
    "q34": (35.0, 10.0),
    "side": (90.0, 4.0),
    "back": (180.0, 4.0),
    "q34back": (145.0, 10.0),
    "top": (0.0, 75.0),
}


def enable_gpu(scene, samples: int = 48) -> str:
    """Cycles on the best GPU backend found (OptiX, CUDA, HIP, oneAPI, Metal), else CPU. Returns the backend."""
    scene.render.engine = "CYCLES"
    picked = "CPU"
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for kind in ("OPTIX", "CUDA", "HIP", "ONEAPI", "METAL"):
            try:
                prefs.compute_device_type = kind
            except TypeError:
                continue
            prefs.get_devices()
            devices = [d for d in prefs.devices if d.type == kind]
            if devices:
                for d in prefs.devices:
                    d.use = d.type == kind
                picked = kind
                break
    except (KeyError, AttributeError):
        pass
    scene.cycles.device = "GPU" if picked != "CPU" else "CPU"
    scene.cycles.samples = int(samples)
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.use_denoising = True
    scene.view_settings.view_transform = "AgX"
    return picked


def clay_material(name: str = "AF_Clay", color=(0.62, 0.6, 0.57)):
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    bsdf = next((n for n in nodes if n.type == "BSDF_PRINCIPLED"), None) or nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Base Color"].default_value = (*color, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.55
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = 0.35
    out = next((n for n in nodes if n.type == "OUTPUT_MATERIAL"), None) or nodes.new("ShaderNodeOutputMaterial")
    if not out.inputs["Surface"].is_linked:
        mat.node_tree.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def bounds(objects) -> tuple[Vector, Vector]:
    lo = Vector((1e9, 1e9, 1e9))
    hi = Vector((-1e9, -1e9, -1e9))
    for ob in objects:
        for corner in ob.bound_box:
            p = ob.matrix_world @ Vector(corner)
            lo = Vector(map(min, lo, p))
            hi = Vector(map(max, hi, p))
    return lo, hi


def setup_stage(scene, objects, clay: bool = True, background=(0.18, 0.18, 0.19)) -> dict:
    """World colour, clay override, three area lights sized to the subject. Returns the frame."""
    world = scene.world or bpy.data.worlds.new("AF_World")
    scene.world = world
    world.use_nodes = True
    bg = next((n for n in world.node_tree.nodes if n.type == "BACKGROUND"), None)
    if bg is not None:
        bg.inputs["Color"].default_value = (*background, 1.0)
        bg.inputs["Strength"].default_value = 0.6
    if clay:
        mat = clay_material()
        for ob in objects:
            if ob.type == "MESH":
                ob.data.materials.clear()
                ob.data.materials.append(mat)
    lo, hi = bounds(objects)
    centre = (lo + hi) / 2
    size = max((hi - lo).length, 1e-3)
    # Key/fill/rim at 160/50/120 W from 1.5 m on a 40 cm figure; watts scale with distance squared.
    distance = size * 3.2
    k = (distance / 1.5) ** 2
    rigs = [("AF_Key", (-1.0, -1.3, 0.9), 160.0), ("AF_Fill", (1.3, -0.9, 0.3), 50.0), ("AF_Rim", (0.4, 1.4, 1.1), 120.0)]
    for name, direction, watts in rigs:
        light = bpy.data.lights.get(name) or bpy.data.lights.new(name, "AREA")
        light.energy = watts * k
        light.size = size * 1.2
        ob = bpy.data.objects.get(name) or bpy.data.objects.new(name, light)
        if ob.name not in scene.collection.objects:
            scene.collection.objects.link(ob)
        ob.location = centre + Vector(direction).normalized() * distance
        ob.rotation_euler = (centre - ob.location).to_track_quat("-Z", "Y").to_euler()
    return {"centre": centre, "size": size, "lo": lo, "hi": hi}


def camera_for(scene, frame: dict, view: str, front: str = "-y", lens: float = 70.0, focus=None, span=None):
    """A camera looking at the subject from a named view. focus/span pick a close-up region."""
    az, el = VIEWS[view]
    sign = -1.0 if front == "-y" else 1.0
    centre = Vector(focus) if focus is not None else frame["centre"]
    size = float(span) if span is not None else frame["size"]
    a, e = math.radians(az), math.radians(el)
    direction = Vector((math.sin(a) * math.cos(e), sign * math.cos(a) * math.cos(e), math.sin(e)))
    cd = bpy.data.cameras.get("AF_Cam") or bpy.data.cameras.new("AF_Cam")
    cd.lens = lens
    cd.sensor_width = 36.0
    cd.clip_start = max(size * 0.01, 0.001)
    cd.clip_end = size * 50
    cam = bpy.data.objects.get("AF_Cam") or bpy.data.objects.new("AF_Cam", cd)
    if cam.name not in scene.collection.objects:
        scene.collection.objects.link(cam)
    # Distance that fits the subject's height in a portrait frame at this lens.
    fov = 2 * math.atan(cd.sensor_width / 2 / lens)
    distance = size * 0.62 / math.tan(fov / 2)
    cam.location = centre + direction * distance
    cam.rotation_euler = (centre - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.camera = cam
    return cam


def render_still(scene, path: str, width: int, height: int) -> str:
    """Render one frame to an absolute path and confirm the file exists: a relative path resolves
    against the saved .blend, and Blender reports success either way."""
    path = os.path.abspath(path)
    scene.render.resolution_x, scene.render.resolution_y = int(width), int(height)
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = path
    bpy.context.scene.render.use_stamp_filename = False  # Blender writes the open .blend's full path into the PNG
    bpy.ops.render.render(write_still=True)
    if not os.path.isfile(path):
        raise RuntimeError(f"the render reported success but wrote no file: {path}")
    return path
