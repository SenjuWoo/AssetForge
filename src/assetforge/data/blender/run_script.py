"""Run a caller's own Blender script inside an AssetForge job.

blender -b [FILE.blend] --python run_script.py -- --script=FILE --out-dir=DIR --name=NAME
    [--input=MESH] [--params=JSON] [--export=auto|glb|none]

The script runs as `__main__` with the output folder as working directory and one
extra global, `AF`:

    AF.out        output folder (the same as the working directory)
    AF.source     the input model's path, already opened or imported; "" without one
    AF.params     the recipe's `args` JSON as a dict
    AF.inputs     {name: path} of every other input file
    AF.path(name) a path in the output folder
    AF.role(name, role)   what a written file is: mesh, texture, image, preview, audio, video, data, source
    AF.primary(name)      the file that is the result
    AF.report[key] = value   numbers worth keeping; they land in the job's report

AssetForge's helpers (afblender, meshkit, claykit, bakekit, sdf_field, ...) import by name.
When the script wrote no GLB, `export=auto` exports the scene it left behind and saves
the .blend. The last stdout line is `AFSCRIPT {json}`.
"""
from __future__ import annotations

import argparse
import json
import os
import runpy
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import bpy  # noqa: E402

import afblender  # noqa: E402
import clay_sheet  # noqa: E402

PREFIX = "AFSCRIPT "


class Job:
    def __init__(self, out: str, source: str, params: dict, inputs: dict):
        self.out, self.source, self.params, self.inputs = out, source, params, inputs
        self.report: dict = {}
        self.roles: dict[str, str] = {}
        self.result = ""

    def path(self, name: str) -> str:
        target = os.path.join(self.out, name)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        return target

    def role(self, name: str, role: str) -> None:
        self.roles[self._name(name)] = role

    def primary(self, name: str) -> None:
        self.result = self._name(name)

    def _name(self, name: str) -> str:
        return os.path.relpath(os.path.join(self.out, name), self.out).replace(os.sep, "/")


def _args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--script", required=True)
    p.add_argument("--out-dir", required=True)
    p.add_argument("--name", default="scene")
    p.add_argument("--input", default="")
    p.add_argument("--params", default="{}")
    p.add_argument("--inputs", default="{}")
    p.add_argument("--export", choices=("auto", "glb", "none"), default="auto")
    return p.parse_args(argv)


def _written(out: str) -> list[str]:
    found = []
    for folder, _, names in os.walk(out):
        found += [os.path.relpath(os.path.join(folder, name), out).replace(os.sep, "/") for name in names]
    return sorted(name for name in found if not name.endswith(".blend1"))


def _geometry() -> bool:
    return any(ob.type in ("MESH", "CURVE", "SURFACE", "META", "FONT", "CURVES") for ob in bpy.context.scene.objects)


def main(a) -> dict:
    t0 = time.time()
    out = os.path.abspath(a.out_dir)
    os.makedirs(out, exist_ok=True)
    source = a.input
    if source:
        clay_sheet._import(source)
    elif bpy.data.filepath:
        source = bpy.data.filepath
    else:
        afblender.empty_scene()
    job = Job(out, source, json.loads(a.params), json.loads(a.inputs))
    os.chdir(out)
    sys.argv = [a.script]
    stopped = None
    try:
        runpy.run_path(a.script, init_globals={"AF": job}, run_name="__main__")
    except SystemExit as exc:
        stopped = exc.code
    if stopped not in (None, 0):
        raise RuntimeError(f"the script stopped itself with exit code {stopped!r}")
    files = _written(out)
    exported = ""
    if a.export == "glb" or (a.export == "auto" and not any(name.lower().endswith(".glb") for name in files)):
        if _geometry():
            exported = f"{a.name}.glb"
            afblender.gltf_export(os.path.join(out, exported), export_format="GLB", export_apply=False,
                                  export_yup=True, **afblender.ANIMATED_EXPORT)
            if not any(name.lower().endswith(".blend") for name in files):
                bpy.ops.wm.save_as_mainfile(filepath=os.path.join(out, f"{a.name}.blend"), copy=True, compress=True)
        elif a.export == "glb":
            raise RuntimeError("export=glb, but the script left no geometry in the scene")
        files = _written(out)
    if job.result and job.result not in files:
        raise RuntimeError(f"AF.primary names {job.result!r}, which the script did not write")
    unknown = [name for name in job.roles if name not in files]
    if unknown:
        raise RuntimeError(f"AF.role names file(s) the script did not write: {', '.join(unknown)}")
    return {"ok": True, "files": files, "roles": job.roles, "primary": job.result, "exported": exported,
            "report": job.report, "seconds": round(time.time() - t0, 2), "blender": bpy.app.version_string}


if __name__ == "__main__":
    wanted = _args()  # read once: the script gets its own sys.argv
    try:
        result = main(wanted)
    except BaseException as exc:  # noqa: BLE001 - the script's own failure is the answer
        # Only the caller's own frames help it: this wrapper's and runpy's come first and are dropped.
        frames = traceback.extract_tb(exc.__traceback__)
        script = os.path.normcase(os.path.abspath(wanted.script))
        start = next((i for i, item in enumerate(frames) if os.path.normcase(os.path.abspath(item.filename)) == script), 0)
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}",
                  "traceback": "".join(traceback.format_list(frames[start:]))[-6000:]}
    sys.stdout.flush()
    print("\n" + PREFIX + json.dumps(result, default=str), flush=True)
    if not result.get("ok"):
        os._exit(1)
