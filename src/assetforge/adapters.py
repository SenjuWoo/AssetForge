"""Thin delegations to external owners. Each function builds an argument list,
runs it with a timeout, and verifies the output it claims to have produced.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

from .util import blender_env, read_json, run


class AdapterError(RuntimeError):
    pass


def blender_gameready(provider: dict, source: Path, out_path: Path, tris: int, texture: int, timeout: float = 900,
                      animations: bool = True) -> dict:
    """Collapse a GLB in Blender to a triangle budget and a texture cap.

    The script lives with the package. ASSETFORGE_SRC lets Blender import
    the same budget helper the tests use, so the limits are not copied.
    """
    script = Path(__file__).resolve().parent / "data" / "blender" / "gameready.py"
    src = str(Path(__file__).resolve().parent.parent)
    command = [
        provider["path"],
        "-b",
        "--factory-startup",
        "--python",
        str(script),
        "--",
        "--input",
        str(source),
        "--out",
        str(out_path),
        "--tris",
        str(int(tris)),
        "--texture",
        str(int(texture)),
        "--animations",
        "1" if animations else "0",
    ]
    result = run(command, timeout=timeout, cwd=out_path.parent, env={"ASSETFORGE_SRC": src})
    result["command"] = command
    if result.get("timed_out"):
        raise AdapterError(f"Blender timed out after {timeout:g}s")
    payload = None
    for line in reversed((result.get("stdout") or "").splitlines()):
        if line.startswith("GAMEREADY "):
            try:
                payload = json.loads(line[len("GAMEREADY "):])
            except ValueError:
                payload = None
            break
    result["report"] = payload
    # The script's own verdict first: it names the real error, which a check
    # of the output file would otherwise replace with "no GLB was written".
    if isinstance(payload, dict) and payload.get("ok") is False:
        raise AdapterError(f"Blender game-ready failed: {payload.get('error')}")
    if result["returncode"] != 0:
        raise AdapterError(f"Blender exited {result['returncode']}: {_tail(result)}")
    if not out_path.exists() or out_path.stat().st_size < 20:
        raise AdapterError("Blender reported success but no GLB was written")
    return result


CONVERTIBLE = (".fbx", ".obj", ".stl", ".ply", ".gltf", ".glb", ".dae", ".abc", ".usd", ".usda", ".usdc", ".usdz", ".blend")
# Formats whose importer some Blender builds no longer ship. Blender 5.0 removed
# the Collada importer; convert.py checks for the operator at run time and says
# so, and probe passes the caveat on with its recommendation.
IMPORTER_CAVEATS = {
    ".dae": "Blender 5.0 and later have no Collada importer; mesh-convert needs Blender 4.x for a .dae "
            "(set BLENDER_EXE to one), or convert the .dae to .fbx/.glb with another tool first",
}


GODOT_SCRIPTS = Path(__file__).resolve().parent / "data" / "godot"


def af_result(stdout: str) -> dict | None:
    """The last `AF_RESULT {json}` line a Godot script printed, or None."""
    payload = None
    for line in (stdout or "").splitlines():
        if line.startswith("AF_RESULT "):
            try:
                payload = json.loads(line[len("AF_RESULT "):])
            except ValueError:
                payload = None
    return payload if isinstance(payload, dict) else None


class GodotProject:
    """A throwaway headless Godot project: files in, `--import`, `--script` runs out.

    One temp folder per use (`with GodotProject(...) as project:`), removed on exit.
    Every run's `ERROR` lines are collected in `errors`; a script reports through one
    `AF_RESULT {json}` line on stdout. Sources are copied in, never touched.
    """

    def __init__(self, provider: dict, name: str, settings: str = "", prefix: str = "assetforge-godot-"):
        self.godot = provider["path"]
        self.version = provider.get("version")
        self.work = Path(tempfile.mkdtemp(prefix=prefix))
        self.errors: list[str] = []
        text = f'config_version=5\n\n[application]\n\nconfig/name="{name}"\n'
        if settings:
            text += "\n" + settings.strip() + "\n"
        (self.work / "project.godot").write_text(text, encoding="utf-8")

    def __enter__(self) -> GodotProject:
        return self

    def __exit__(self, *exc) -> None:
        _remove_work(self.work)

    def add(self, relative: str, source: Path | bytes | str) -> Path:
        """Copy a file (or write bytes/text) into the project at `relative`."""
        target = self.work / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(source, bytes):
            target.write_bytes(source)
        elif isinstance(source, str):
            target.write_text(source, encoding="utf-8")
        else:
            shutil.copyfile(source, target)
        return target

    def add_script(self, name: str) -> str:
        """Copy one of AssetForge's own Godot scripts in; returns its res:// path."""
        self.add(name, GODOT_SCRIPTS / name)
        return "res://" + name

    def add_tree(self, relative: str, source: Path) -> Path:
        target = self.work / relative
        shutil.copytree(source, target, dirs_exist_ok=True)
        return target

    def _collect(self, result: dict) -> None:
        for line in (result.get("stderr") or "").splitlines():
            line = line.strip()
            if line.startswith("ERROR") and line not in self.errors:
                self.errors.append(line)

    def import_assets(self, timeout: float, expect: str | None = None, what: str = "the file") -> dict:
        """`--import`; with `expect` (a glob under .godot/imported) the import must have written it."""
        imported = run([self.godot, "--headless", "--path", str(self.work), "--import"], timeout=timeout)
        self._collect(imported)
        if imported["timed_out"]:
            raise AdapterError(f"Godot import timed out after {timeout:g}s")
        found = sorted((self.work / ".godot" / "imported").glob(expect)) if expect else []
        if imported["returncode"] != 0 or (expect and not found):
            tail = (imported.get("stderr") or imported.get("stdout") or "")[-800:]
            raise AdapterError(f"Godot did not import {what} (exit {imported['returncode']}): {tail}")
        imported["found"] = found
        return imported

    def script(self, res_path: str, args: list[str] | None = None, timeout: float = 300, fixed_fps: int | None = None,
               what: str = "Godot run", require_ok: bool = True) -> dict:
        """Run a `--script`; returns its AF_RESULT payload (with `_returncode`)."""
        command = [self.godot, "--headless", "--path", str(self.work)]
        if fixed_fps:
            command += ["--fixed-fps", str(int(fixed_fps))]
        command += ["--script", res_path]
        if args:
            command += ["--", *[str(arg) for arg in args]]
        ran = run(command, timeout=timeout)
        self._collect(ran)
        if ran["timed_out"]:
            raise AdapterError(f"{what} timed out after {timeout:g}s")
        payload = af_result(ran.get("stdout") or "")
        if payload is None:
            raise AdapterError(f"{what}: Godot ran but reported no result: "
                               + ((ran.get("stderr") or ran.get("stdout") or "")[-800:]))
        if require_ok and not payload.get("ok"):
            raise AdapterError(f"{what} failed: {payload.get('error') or ran['returncode']}")
        payload["_returncode"] = ran["returncode"]
        return payload


def godot_import_check(provider: dict, source: Path, timeout: float = 300) -> dict:
    """Import a GLB into a throwaway Godot project, then load and instantiate it.

    Two engine runs: `--import` writes the imported scene, and a second run loads
    that scene and counts its nodes. The project lives in a temporary folder and
    is removed; the source file is copied, never touched.
    """
    with GodotProject(provider, "AssetForgeImportCheck") as project:
        project.add("asset.glb", source)
        script = project.add_script("import_check.gd")
        imported = project.import_assets(timeout, expect="asset.glb-*.scn")
        payload = project.script(script, timeout=timeout, what="Godot load", require_ok=False)
        if not payload.get("ok") or payload["_returncode"] != 0:
            raise AdapterError(f"Godot could not load the imported scene: {payload.get('error') or payload['_returncode']}")
        nodes = {str(key): int(value) for key, value in (payload.get("nodes") or {}).items()}
        return {
            "engine": "godot",
            "engine_version": provider.get("version"),
            "imported_scene_bytes": imported["found"][0].stat().st_size,
            "nodes": nodes,
            "meshes": nodes.get("MeshInstance3D", 0),
            "skeletons": nodes.get("Skeleton3D", 0),
            "animations": list(payload.get("animations") or []),
            "engine_errors": project.errors[:20],
        }


GODOT_JOLT = "Jolt Physics"


def godot_physics_check(provider: dict, source: Path, drop: float = 1.0, seconds: float = 10.0, tilt: float = 7.0,
                        timeout: float = 300) -> dict:
    """Drop a GLB onto a floor in a throwaway Godot project running Jolt Physics.

    Two engine runs, like the import check: `--import`, then the physics script at a
    fixed 60 Hz tick (`--fixed-fps 60`, so a 10 s drop simulates in well under that).
    Collision comes from the asset's own collision nodes when it has them (Godot's
    -colonly/-convcolonly import hints), else from a convex hull per mesh. The project
    lives in a temporary folder and is removed; the source file is copied, never touched.
    """
    with GodotProject(provider, "AssetForgePhysicsCheck", f'[physics]\n\n3d/physics_engine="{GODOT_JOLT}"',
                      prefix="assetforge-physics-") as project:
        project.add("asset.glb", source)
        script = project.add_script("physics_check.gd")
        project.import_assets(timeout, expect="asset.glb-*.scn")
        payload = project.script(script, [f"{drop:g}", f"{seconds:g}", f"{tilt:g}"], timeout=timeout, fixed_fps=60,
                                 what="Godot drop test")
        payload.pop("_returncode", None)
        payload["engine"] = "godot"
        payload["engine_version"] = provider.get("version")
        payload["engine_errors"] = project.errors[:20]
        return payload


def godot_navmesh_bake(provider: dict, source: Path, out_json: Path, *, agent_radius: float, agent_height: float,
                       max_slope: float, max_climb: float, cell_size: float, cell_height: float,
                       save_to: Path | None = None, timeout: float = 300) -> dict:
    """Bake a navigation mesh over a GLB in a throwaway headless Godot project.

    Godot's NavigationServer3D (Recast) parses the imported scene's meshes and static
    colliders and bakes; the script writes the baked polygons and the parsed source
    triangles to `out_json`. With `save_to` the NavigationMesh is saved as a .tres and a
    second Godot run proves it loads. The source file is copied, never touched."""
    cell = f"{cell_size:g}"
    settings = f"[navigation]\n\n3d/default_cell_size={cell}\n3d/default_cell_height={cell_height:g}\n"
    with GodotProject(provider, "AssetForgeNavmeshCheck", settings, prefix="assetforge-nav-") as project:
        project.add("asset.glb", source)
        script = project.add_script("navmesh_check.gd")
        project.import_assets(timeout, expect="asset.glb-*.scn")
        saved_res = "res://navmesh.tres" if save_to else "-"
        payload = project.script(script, [str(out_json), f"{agent_radius:g}", f"{agent_height:g}", f"{max_slope:g}",
                                          f"{max_climb:g}", cell, f"{cell_height:g}", saved_res],
                                 timeout=timeout, what="Godot navmesh bake")
        payload.pop("_returncode", None)
        if save_to and payload.get("saved"):
            loader = project.add_script("navmesh_load.gd")
            loaded = project.script(loader, [saved_res], timeout=timeout, what="Godot navmesh reload")
            payload["reloaded_polygons"] = int(loaded.get("polygons") or 0)
            save_to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(project.work / "navmesh.tres", save_to)
            payload["saved"] = str(save_to)
        payload["engine"] = "godot"
        payload["engine_version"] = provider.get("version")
        payload["engine_errors"] = project.errors[:20]
        return payload


def _remove_work(work: Path, seconds: float = 20.0) -> None:
    """Delete a throwaway project. An engine stopped at its time limit still holds files for a moment, so
    one attempt left the whole project behind."""
    deadline = time.monotonic() + seconds
    while True:
        shutil.rmtree(work, ignore_errors=True)
        if not work.exists() or time.monotonic() >= deadline:
            return
        time.sleep(0.25)


def unreal_import_check(provider: dict, source: Path, timeout: float = 300) -> dict:
    """Import a GLB into a throwaway Unreal project with UnrealEditor-Cmd.

    One engine run: `-run=pythonscript -script=import_check.py` imports through
    Interchange and saves the assets under Content/AFCheck. The project lives in
    a temporary folder and is removed; the source file is copied, never touched.
    """
    from .util import write_json

    script = Path(__file__).resolve().parent / "data" / "unreal" / "import_check.py"
    editor_cmd = str((provider.get("details") or {}).get("editor_cmd") or "")
    if not editor_cmd or not Path(editor_cmd).is_file():
        raise AdapterError("UnrealEditor-Cmd.exe was not found in the engine folder")
    version = str(provider.get("version") or "5.9")
    association = ".".join(version.split(".")[:2])
    work = Path(tempfile.mkdtemp(prefix="assetforge-unreal-"))
    try:
        (work / "Content").mkdir()
        uproject = work / "AFCheck.uproject"
        write_json(uproject, {
            "FileVersion": 3,
            "EngineAssociation": association,
            "Plugins": [
                {"Name": "PythonScriptPlugin", "Enabled": True},
                {"Name": "EditorScriptingUtilities", "Enabled": True},
            ],
        })
        shutil.copyfile(source, work / "asset.glb")
        shutil.copyfile(script, work / "import_check.py")
        command = [editor_cmd, str(uproject), "-run=pythonscript", f"-script={work / 'import_check.py'}",
                   "-unattended", "-nosplash", "-nullrhi", "-nosound", "-stdout", "-FullStdOutLogOutput",
                   "-nop4", "-nosourcecontrol"]
        result = run(command, timeout=timeout, cwd=work, env={"AF_GLB": str(work / "asset.glb")})
        if result.get("timed_out"):
            raise AdapterError(f"Unreal import timed out after {timeout:g}s; on a busy PC give it longer (--timeout)")
        output = f"{result.get('stdout', '')}\n{result.get('stderr', '')}"
        payload = None
        for line in output.splitlines():
            if "AF_RESULT " in line:
                try:
                    payload = json.loads(line.split("AF_RESULT ", 1)[1])
                except ValueError:
                    payload = None
        if not isinstance(payload, dict):
            raise AdapterError(f"Unreal ran but reported no result (exit {result.get('returncode')}): " + output[-800:])
        if not payload.get("ok"):
            raise AdapterError("Unreal could not import the file: " + str(payload.get("error") or result.get("returncode")))
        objects = [str(item) for item in payload.get("objects") or []]
        classes = [str(item) for item in payload.get("classes") or []]
        saved = sorted(str(path.relative_to(work)) for path in (work / "Content").rglob("*.uasset"))
        errors = [line.strip() for line in output.splitlines() if "Error:" in line]
        return {
            "engine": "unreal",
            "engine_version": provider.get("version"),
            "imported": payload.get("imported") or [],
            "objects": objects,
            "classes": classes,
            "meshes": sum(1 for kind in classes if kind in ("StaticMesh", "SkeletalMesh")),
            "skeletons": sum(1 for kind in classes if kind == "SkeletalMesh"),
            "animations": [name for name, kind in zip(objects, classes) if kind in ("AnimSequence", "AnimMontage")],
            "saved_assets": saved,
            "engine_errors": errors[:20],
        }
    finally:
        _remove_work(work)


def blender_convert(provider: dict, source: Path, out_path: Path, animations: bool = True, timeout: float = 900) -> dict:
    """Import any mesh format the installed Blender reads and write one GLB."""
    script = Path(__file__).resolve().parent / "data" / "blender" / "convert.py"
    command = [
        provider["path"], "-b", "--factory-startup", "--python", str(script), "--",
        "--input", str(source), "--out", str(out_path), "--animations", "1" if animations else "0",
    ]
    result = run(command, timeout=timeout, cwd=out_path.parent)
    result["command"] = command
    if result.get("timed_out"):
        raise AdapterError(f"Blender timed out after {timeout:g}s")
    payload = None
    for line in reversed((result.get("stdout") or "").splitlines()):
        if line.startswith("CONVERT "):
            try:
                payload = json.loads(line[len("CONVERT "):])
            except ValueError:
                payload = None
            break
    result["report"] = payload
    if isinstance(payload, dict) and payload.get("ok") is False:
        raise AdapterError(f"Blender could not convert {source.name}: {payload.get('error')}")
    if result["returncode"] != 0:
        raise AdapterError(f"Blender exited {result['returncode']}: {(result.get('stderr') or result.get('stdout') or '')[-800:]}")
    if not out_path.exists() or out_path.stat().st_size < 20:
        raise AdapterError("Blender reported success but no GLB was written")
    return result


def blender_lattice(provider: dict, source: Path, out_blend: Path, out_glb: Path | None = None,
                    region: str = "hourglass", amount: float = 0.0, depth: float = 0.0,
                    falloff: float = 1.0, center: tuple | None = None, front: str = "-y",
                    anchor: str = "fractions",
                    objects: str = "", preview_dir: Path | None = None,
                    preview_size: int = 640, timeout: float = 900) -> dict:
    """Reshape a .blend or GLB with a Blender lattice cage.

    The cage script puts one lattice object over the targets' combined
    bounds and a Lattice modifier (GREASE_PENCIL_LATTICE on stroke objects)
    before each target's Armature modifier, so the rig still poses the
    reshaped body. The source file is never modified: the shaped copy is
    written to `out_blend`.
    """
    script = Path(__file__).resolve().parent / "data" / "blender" / "lattice.py"
    src = str(Path(__file__).resolve().parent.parent)
    suffix = source.suffix.lower()
    command = [provider["path"], "-b"]
    if suffix == ".blend":
        command += [str(source)]
    elif suffix == ".glb":
        command += ["--factory-startup"]
    else:
        raise AdapterError(f"{suffix or 'this file'} cannot be lattice-shaped; use a .blend or .glb")
    command += [
        "--python", str(script), "--",
        f"--out-blend={out_blend}",
        f"--region={region}",
        f"--amount={float(amount):g}",
        f"--depth={float(depth):g}",
        f"--falloff={float(falloff):g}",
        f"--front={front}",
        f"--anchor={anchor}",
        f"--objects={objects or ''}",
        f"--preview-size={int(preview_size)}",
    ]
    if suffix == ".glb":
        command += [f"--input={source}"]
    if center:
        command += [f"--center={','.join(f'{float(v):g}' for v in center)}"]
    if out_glb is not None:
        command += [f"--out-glb={out_glb}"]
    if preview_dir is not None:
        command += [f"--preview-dir={preview_dir}"]
    result = run(command, timeout=timeout, cwd=out_blend.parent, env={"ASSETFORGE_SRC": src})
    result["command"] = command
    if result.get("timed_out"):
        raise AdapterError(f"Blender timed out after {timeout:g}s")
    payload = None
    for line in reversed((result.get("stdout") or "").splitlines()):
        if line.startswith("LATTICE "):
            try:
                payload = json.loads(line[len("LATTICE "):])
            except ValueError:
                payload = None
            break
    result["report"] = payload
    if isinstance(payload, dict) and payload.get("ok") is False:
        raise AdapterError(f"Blender could not reshape {source.name}: {payload.get('error')}")
    if result["returncode"] != 0:
        raise AdapterError(f"Blender exited {result['returncode']}: {(result.get('stderr') or result.get('stdout') or '')[-800:]}")
    if not out_blend.exists() or out_blend.stat().st_size < 1000:
        raise AdapterError("Blender reported success but no reshaped .blend was written")
    if out_glb is not None and not out_glb.exists():
        raise AdapterError("Blender reported success but no GLB was written")
    return result


BLEND_IMPORTS = (".glb", ".gltf", ".stl", ".obj", ".ply", ".fbx")


def blender_script(provider: dict, script: str, prefix: str, args: list[str], *, blend: Path | None = None,
                   source: Path | None = None, cwd: Path, timeout: float = 900, what: str = "run") -> dict:
    """Run one of AssetForge's own Blender scripts (data/blender/<script>) and return its report.

    `blend` opens a .blend as Blender's main file; `source` hands a mesh file to the
    script as --input (a .blend source is opened instead). The script prints
    `<prefix>{json}` as its last report line; `ok: false` there, a non-zero exit or a
    missing report raise AdapterError with the script's own message."""
    path = Path(__file__).resolve().parent / "data" / "blender" / script
    command = [provider["path"], "-b"]
    extra: list[str] = []
    if source is not None and source.suffix.lower() == ".blend":
        blend, source = source, None
    if blend is not None:
        command += [str(blend)]
    else:
        command += ["--factory-startup"]
    if source is not None:
        if source.suffix.lower() not in BLEND_IMPORTS:
            raise AdapterError(f"{source.suffix or 'this file'} is not a model Blender can open here; "
                               f"use .blend or {', '.join(BLEND_IMPORTS)}")
        extra = [f"--input={source}"]
    command += ["--python", str(path), "--", *args, *extra]
    result = run(command, timeout=timeout, cwd=cwd)
    result["command"] = command
    if result.get("timed_out"):
        raise AdapterError(f"Blender timed out after {timeout:g}s ({script})")
    payload = None
    for line in reversed((result.get("stdout") or "").splitlines()):
        if line.startswith(prefix):
            try:
                payload = json.loads(line[len(prefix):])
            except ValueError:
                payload = None
            break
    if isinstance(payload, dict) and payload.get("ok") is False:
        raise AdapterError(f"Blender could not {what}: {payload.get('error')}")
    if payload is None:
        tail = (result.get("stderr") or result.get("stdout") or result.get("error") or "")[-800:]
        raise AdapterError(f"Blender wrote no {prefix.strip()} report (exit {result.get('returncode')}): {tail}")
    if result.get("returncode") not in (0, None):
        raise AdapterError(f"Blender exited {result['returncode']} after {script}")
    result["report"] = payload
    return result


def blender_jiggle(provider: dict, source: Path, out_blend: Path,
                   regions: str = "chest", bones: str = "", stiffness: float = 90.0,
                   damping: float = 0.25, amplitude: float = 0.65, gravity: float = 0.0,
                   frames: tuple | None = None, preview_dir: Path | None = None,
                   preview_size: int = 480, timeout: float = 900) -> dict:
    """Add baked jiggle secondary bones to a .blend or GLB character.

    Secondary bones are inserted under each driver bone (chest gets painted
    proximity weights; hair/skirt strands swing as inserted links), and a
    spring simulation driven by the driver's own animation is baked to
    rotation keys, so the result needs no addon at runtime. The source
    file is never modified.
    """
    script = Path(__file__).resolve().parent / "data" / "blender" / "jiggle.py"
    src = str(Path(__file__).resolve().parent.parent)
    suffix = source.suffix.lower()
    command = [provider["path"], "-b"]
    if suffix == ".blend":
        command += [str(source)]
    elif suffix == ".glb":
        command += ["--factory-startup"]
    else:
        raise AdapterError(f"{suffix or 'this file'} cannot take jiggle bones; use a .blend or .glb")
    command += [
        "--python", str(script), "--",
        f"--out-blend={out_blend}",
        f"--regions={regions}",
        f"--bones={bones or ''}",
        f"--stiffness={float(stiffness):g}",
        f"--damping={float(damping):g}",
        f"--amplitude={float(amplitude):g}",
        f"--gravity={float(gravity):g}",
        f"--preview-size={int(preview_size)}",
    ]
    if suffix == ".glb":
        command += [f"--input={source}"]
    if frames:
        command += [f"--frames={int(frames[0])}-{int(frames[1])}"]
    if preview_dir is not None:
        command += [f"--preview-dir={preview_dir}"]
    result = run(command, timeout=timeout, cwd=out_blend.parent, env={"ASSETFORGE_SRC": src})
    result["command"] = command
    if result.get("timed_out"):
        raise AdapterError(f"Blender timed out after {timeout:g}s")
    payload = None
    for line in reversed((result.get("stdout") or "").splitlines()):
        if line.startswith("JIGGLE "):
            try:
                payload = json.loads(line[len("JIGGLE "):])
            except ValueError:
                payload = None
            break
    result["report"] = payload
    if isinstance(payload, dict) and payload.get("ok") is False:
        raise AdapterError(f"Blender could not add jiggle bones to {source.name}: {payload.get('error')}")
    if result["returncode"] != 0:
        raise AdapterError(f"Blender exited {result['returncode']}: {(result.get('stderr') or result.get('stdout') or '')[-800:]}")
    if not out_blend.exists() or out_blend.stat().st_size < 1000:
        raise AdapterError("Blender reported success but no jiggle .blend was written")
    return result


def blender_retarget(provider: dict, target: Path, bvh: Path, skills_dir: Path, out_glb: Path,
                     out_blend: Path | None = None, name: str = "", in_place: bool = False,
                     bone_map: str = "auto", frames: tuple | None = None, armature: str = "",
                     bvh_scale: float = 1.0, preview_dir: Path | None = None,
                     preview_size: int = 360, align_rest: bool = True, timeout: float = 900) -> dict:
    """Retarget a BVH clip onto a rigged character and export an animated GLB.

    The BVH is imported as its own armature and blender-skills'
    `blender-animation/scripts/retarget.py` writes the clip onto the target
    rig (world-space rotation deltas, hips travel scaled by hip height);
    the source rig is removed before export. The target file is never
    modified: a .blend is opened read-only and saved as a copy.
    """
    script = Path(__file__).resolve().parent / "data" / "blender" / "retarget.py"
    src = str(Path(__file__).resolve().parent.parent)
    suffix = target.suffix.lower()
    command = [provider["path"], "-b"]
    if suffix == ".blend":
        command += [str(target)]
    elif suffix in (".glb", ".gltf", ".vrm", ".fbx"):
        command += ["--factory-startup"]
    else:
        raise AdapterError(f"{suffix or 'this file'} cannot take a retargeted clip; use .blend, .glb, .gltf, .vrm or .fbx")
    if bvh.suffix.lower() != ".bvh":
        raise AdapterError(f"the motion must be a .bvh file, got {bvh.name}")
    command += [
        "--python", str(script), "--",
        f"--bvh={bvh}",
        f"--skills-dir={skills_dir}",
        f"--out-glb={out_glb}",
        f"--map={bone_map or 'auto'}",
        f"--bvh-scale={float(bvh_scale):g}",
        f"--preview-size={int(preview_size)}",
    ]
    if suffix != ".blend":
        command += [f"--input={target}"]
    if out_blend is not None:
        command += [f"--out-blend={out_blend}"]
    if name:
        command += [f"--name={name}"]
    if in_place:
        command += ["--in-place"]
    if not align_rest:
        command += ["--no-align-rest"]
    if frames:
        command += [f"--frames={int(frames[0])},{int(frames[1])}"]
    if armature:
        command += [f"--armature={armature}"]
    if preview_dir is not None:
        command += [f"--preview-dir={preview_dir}"]
    result = run(command, timeout=timeout, cwd=out_glb.parent, env={"ASSETFORGE_SRC": src})
    result["command"] = command
    if result.get("timed_out"):
        raise AdapterError(f"Blender timed out after {timeout:g}s")
    payload = None
    for line in reversed((result.get("stdout") or "").splitlines()):
        if line.startswith("RETARGET "):
            try:
                payload = json.loads(line[len("RETARGET "):])
            except ValueError:
                payload = None
            break
    result["report"] = payload
    if isinstance(payload, dict) and payload.get("ok") is False:
        raise AdapterError(f"Blender could not retarget {bvh.name} onto {target.name}: {payload.get('error')}")
    if result["returncode"] != 0:
        raise AdapterError(f"Blender exited {result['returncode']}: {(result.get('stderr') or result.get('stdout') or '')[-800:]}")
    if not out_glb.exists() or out_glb.stat().st_size < 1000:
        raise AdapterError("Blender reported success but no retargeted GLB was written")
    return result


def blender_sprites(provider: dict, source: Path, out_dir: Path, directions: int = 8, pitch: float = 30.0,
                    yaw: float = 0.0, size: int = 128, frames: int = 8, animations: str = "all",
                    engine: str = "workbench", antialias: bool = True, outline: bool = False,
                    pivot: str = "auto", timeout: float = 1800) -> dict:
    """Render a GLB as sprite frames in Blender and return the script's report:
    facings with their anchors, animations, and one entry per frame file."""
    script = Path(__file__).resolve().parent / "data" / "blender" / "sprites.py"
    out_dir.mkdir(parents=True, exist_ok=True)
    command = [
        provider["path"], "-b", "--factory-startup", "--python", str(script), "--",
        "--input", str(source), "--out", str(out_dir), "--directions", str(int(directions)),
        "--pitch", f"{float(pitch):g}", "--yaw", f"{float(yaw):g}", "--size", str(int(size)),
        "--frames", str(int(frames)), "--animations", animations or "none", "--engine", engine,
        "--antialias", "1" if antialias else "0", "--outline", "1" if outline else "0", "--pivot", pivot,
    ]
    result = run(command, timeout=timeout, cwd=out_dir)
    if result.get("timed_out"):
        raise AdapterError(f"Blender timed out after {timeout:g}s")
    payload = None
    for line in reversed((result.get("stdout") or "").splitlines()):
        if line.startswith("SPRITES "):
            try:
                payload = json.loads(line[len("SPRITES "):])
            except ValueError:
                payload = None
            break
    if isinstance(payload, dict) and payload.get("ok") is False:
        raise AdapterError(f"Blender could not render {source.name}: {payload.get('error')}")
    if result["returncode"] != 0 or not isinstance(payload, dict):
        raise AdapterError(f"Blender exited {result['returncode']}: {_tail(result)}")
    missing = [item["file"] for item in payload.get("files") or [] if not (out_dir / item["file"]).is_file()]
    if not payload.get("files") or missing:
        raise AdapterError(f"Blender reported frames that are not there: {missing[:5] or 'none'}")
    payload["command"] = command
    return payload


DDS_COMPRESSION = ("dxt1", "dxt5", "none")


def magick_dds(provider: dict, source: Path, target: Path, compression: str = "dxt5", mipmaps: bool = True,
               timeout: float = 300) -> dict:
    """Encode an image as DDS with ImageMagick: DXT1 (no alpha), DXT5 (alpha)
    or uncompressed, with a full mipmap chain unless turned off."""
    if compression not in DDS_COMPRESSION:
        raise AdapterError(f"DDS compression must be one of {', '.join(DDS_COMPRESSION)}")
    target.parent.mkdir(parents=True, exist_ok=True)
    command = [provider["path"], str(source), "-define", f"dds:compression={compression}"]
    if not mipmaps:
        command += ["-define", "dds:mipmaps=0"]
    command.append(str(target))
    result = run(command, timeout=timeout, cwd=target.parent)
    result["command"] = command
    if result.get("timed_out"):
        raise AdapterError(f"ImageMagick timed out after {timeout:g}s")
    if result["returncode"] != 0:
        raise AdapterError(f"ImageMagick exited {result['returncode']}: {_tail(result)}")
    if not target.is_file() or target.stat().st_size < 128 or _head(target, 4) != b"DDS ":
        raise AdapterError("ImageMagick reported success but wrote no DDS file")
    return result


def _head(path: Path, size: int) -> bytes:
    with open(path, "rb") as handle:
        return handle.read(size)


def blender_build(provider: dict, out_path: Path, timeout: float = 240) -> dict:
    script = Path(__file__).resolve().parent / "blender_sample.py"
    command = [
        provider["path"],
        "-b",
        "--factory-startup",
        "--python",
        str(script),
        "--",
        "--out",
        str(out_path),
    ]
    result = run(command, timeout=timeout, cwd=out_path.parent)
    result["command"] = command
    if result.get("timed_out"):
        raise AdapterError(f"Blender timed out after {timeout:g}s")
    if result["returncode"] != 0:
        raise AdapterError(f"Blender exited {result['returncode']}: {result['stderr'][-800:] or result['stdout'][-800:]}")
    if not out_path.exists() or out_path.stat().st_size < 20:
        raise AdapterError("Blender reported success but no GLB was written")
    return result


PS_PARAM = re.compile(r"^\s*\[[A-Za-z\[\]]+\]\$([A-Za-z]+)", re.M)


def comfy_generate_flags(root: Path) -> set[str]:
    """The parameters this comfy-forge's `image-stack.ps1` declares. Newer
    releases add options (a negative prompt, image to image, transparency);
    asking the script itself keeps AssetForge working with every release."""
    try:
        text = (Path(root) / "TOOLS" / "image-stack.ps1").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return set()
    start = text.find("param(")
    end = text.find("$ErrorActionPreference", start)
    return set(PS_PARAM.findall(text[start:end if end > start else None])) if start >= 0 else set()


def _generate_options(root: Path, params: dict, init_image: Path | None, mask_image: Path | None = None) -> list[str]:
    """Optional `generate` arguments, each checked against what the installed
    comfy-forge accepts before anything runs."""
    wanted: list[tuple[str, list[str]]] = []
    negative = str(params.get("negative") or "").strip()
    if negative:
        wanted.append(("Negative", [negative]))
    creativity = str(params.get("creativity") or "").strip()
    if init_image is not None:
        wanted.append(("InitImage", [str(init_image)]))
        if creativity:
            try:
                value = float(creativity)
            except ValueError as exc:
                raise AdapterError(f"creativity must be a number, got {creativity!r}") from exc
            if not 0.0 <= value <= 1.0:
                raise AdapterError("creativity must be between 0 (keep the picture) and 1 (ignore it)")
            wanted.append(("Creativity", [f"{value:g}"]))
    elif creativity:
        raise AdapterError("creativity applies to image to image; pass --input init=<picture> with it")
    if mask_image is not None:
        if init_image is None:
            raise AdapterError("a mask applies to image to image; pass --input init=<picture> with it")
        wanted.append(("Mask", [str(mask_image)]))
    lora = str(params.get("lora") or "").strip()
    if lora:
        wanted.append(("Lora", [lora]))
    upscale = str(params.get("upscale") or "").strip()
    if upscale:
        try:
            factor = float(upscale)
        except ValueError as exc:
            raise AdapterError(f"upscale must be a number, got {upscale!r}") from exc
        if not 1.0 < factor < float("inf"):
            raise AdapterError("upscale must be more than 1 (empty leaves it off)")
        wanted.append(("Upscale", [f"{factor:g}"]))
    if params.get("transparent") is True:
        wanted.append(("Transparent", []))
    if params.get("seamless") is True:
        wanted.append(("Tileable", []))
    known = comfy_generate_flags(root) if wanted else set()
    missing = [name for name, _ in wanted if name not in known]
    if missing:
        raise AdapterError(
            f"this comfy-forge has no {', '.join('-' + name for name in missing)} for `generate`; "
            "update comfy-forge (0.11.0 adds them) or leave that option unset")
    return [part for name, values in wanted for part in (f"-{name}", *values)]


def comfykit_generate(root: Path, params: dict, out_dir: Path, timeout: float = 900, port: int = 0,
                      init_image: Path | None = None, mask_image: Path | None = None) -> dict:
    """Run comfy-forge's `image-stack.ps1 generate`. `port` names a SwarmUI
    other than the one in its settings (one AssetForge started for the job);
    `init_image` makes it image to image."""
    powershell = shutil.which("powershell") or shutil.which("pwsh")
    if not powershell:
        raise AdapterError("PowerShell is required to delegate to comfy-forge")
    prompt = str(params.get("prompt") or "").strip()
    if not prompt:
        raise AdapterError("prompt is required for comfy-forge generation")
    suffix = str(params.get("prompt_suffix") or "").strip()
    if suffix:
        prompt = f"{prompt}, {suffix}"
    preset = str(params.get("preset") or "").strip()
    width = int(params.get("width") or 1024)
    height = int(params.get("height") or 1024)
    if width < 64 or height < 64:
        raise AdapterError("width and height must be at least 64")
    script = root / "TOOLS" / "image-stack.ps1"
    command = [
        powershell,
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(script),
        "generate",
        "-Prompt",
        prompt,
        "-Width",
        str(width),
        "-Height",
        str(height),
        "-Seed",
        str(params.get("seed", -1)),
        "-Count",
        str(max(1, int(params.get("count") or 1))),
        "-Out",
        str(out_dir),
    ]
    if preset:
        command.extend(["-Preset", preset])
    if params.get("model"):
        command.extend(["-Model", str(params["model"])])
    steps = int(params.get("steps") or 0)
    if steps:
        if steps < 1:
            raise AdapterError("steps must be 1 or more (0 keeps the preset's)")
        command.extend(["-Steps", str(steps)])
    cfg = str(params.get("cfg") or "").strip()
    if cfg:
        try:
            value = float(cfg)
        except ValueError as exc:
            raise AdapterError(f"cfg must be a number, got {cfg!r}") from exc
        if not 0 < value < float("inf"):
            raise AdapterError("cfg must be more than 0 (empty keeps the preset's)")
        command.extend(["-Cfg", f"{value:g}"])
    if port:
        command.extend(["-Port", str(int(port))])
    options = _generate_options(root, params, init_image, mask_image)
    command.extend(options)
    result = run(command, timeout=timeout, cwd=root)
    result["command"] = command
    result["prompt"] = prompt
    result["seamless"] = "-Tileable" in options
    if result.get("timed_out"):
        raise AdapterError(f"comfy-forge generate timed out after {timeout:g}s")
    if result["returncode"] != 0:
        raise AdapterError(f"comfy-forge generate exited {result['returncode']}: {(result['stderr'] or result['stdout'])[-800:]}")
    return result


def comfy_music(root: Path, url: str, args: list[str], out_dir: Path, timeout: float = 1800) -> dict:
    """Run comfy-forge's `TOOLS/music.py generate` (stdlib only, so AssetForge's
    own interpreter runs it) and return its closing JSON line."""
    script = root / "TOOLS" / "music.py"
    out_dir.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, str(script), "generate", "--url", url, "--out", str(out_dir),
               "--timeout", str(int(timeout)), *args]
    result = run(command, timeout=timeout + 60, cwd=root)
    if result.get("timed_out"):
        raise AdapterError(f"comfy-forge music timed out after {timeout:g}s")
    lines = [line for line in (result.get("stdout") or "").splitlines() if line.strip()]
    if result["returncode"] != 0:
        reason = "; ".join(line.strip() for line in lines if line.startswith(("FAIL", "UNVERIFIED", "error")))
        raise AdapterError(f"comfy-forge music exited {result['returncode']}: {reason or _tail(result)}")
    try:
        data = json.loads(lines[-1])
    except (IndexError, ValueError) as exc:
        raise AdapterError(f"comfy-forge music printed no result line: {_tail(result)}") from exc
    files = [Path(item) for item in data.get("files") or []]
    missing = [str(item) for item in files if not item.is_file()]
    if not files or missing:
        raise AdapterError(f"comfy-forge music reported files that are not there: {missing or 'none'}")
    try:
        inside = all(item.resolve().is_relative_to(out_dir.resolve()) for item in files)
    except OSError:
        inside = False
    if not inside:
        raise AdapterError("comfy-forge music wrote outside the assigned folder")
    data["files"] = files
    return data


def comfy_variants(root: Path, tool: str) -> dict:
    """The model variants this comfy-forge's `TOOLS/<tool>.py` offers ({name: {"title", ...}}); {} when it cannot say.
    Asked of the installed release every time, so a model it gains works here the same day."""
    result = run([sys.executable, str(Path(root) / "TOOLS" / f"{tool}.py"), "variants", "--json"], timeout=60, cwd=root)
    try:
        data = json.loads(result.get("stdout") or "")
    except ValueError:
        return {}
    return data if result.get("returncode") == 0 and isinstance(data, dict) else {}


def check_variant(root: Path, tool: str, wanted: str) -> str:
    """`wanted` if this comfy-forge has it, checked before a backend starts. "" means comfy-forge's own default."""
    wanted = str(wanted or "").strip()
    if wanted:
        known = comfy_variants(root, tool)
        if known and wanted not in known:
            raise AdapterError(f"this comfy-forge has no {tool} variant {wanted!r}; it has {', '.join(known)} (empty uses its default)")
    return wanted


def comfy_workflow(root: Path, url: str, workflow: str, out_dir: Path, *, prompt: str = "", inputs: list[Path] = (),
                   sets: dict | None = None, seed: str = "", count: int = 1, name: str = "", timeout: float = 3600) -> dict:
    """Run comfy-forge's `TOOLS/workflow.py run` (stdlib only): any template, workflow file or saved graph the
    installed ComfyUI can run. Returns its closing JSON line with `files` as paths inside `out_dir`. Workflows on a
    paid API are refused by comfy-forge, because `--paid` is never passed."""
    out_dir.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, str(root / "TOOLS" / "workflow.py"), "run", workflow, "--url", url, "--no-start", "--json",
               "--out", str(out_dir), "--count", str(int(count)), "--timeout", str(int(timeout))]
    command += [f"--prompt={prompt}"] if prompt else []
    command += ["--input", *(str(path) for path in inputs)] if inputs else []
    command += [f"--set={key}={value if isinstance(value, str) else json.dumps(value)}" for key, value in (sets or {}).items()]
    command += [f"--seed={seed}"] if seed else []
    command += [f"--name={name}"] if name else []
    result = run(command, timeout=timeout * max(1, int(count)) + 300, cwd=root)
    if result.get("timed_out"):
        raise AdapterError(f"comfy-forge workflow timed out after {timeout:g}s a run")
    lines = [line for line in (result.get("stdout") or "").splitlines() if line.strip()]
    data = None
    for line in reversed(lines):
        if line.lstrip().startswith("{"):
            try:
                data = json.loads(line)
            except ValueError:
                data = None
            break
    if result["returncode"] != 0 or not isinstance(data, dict) or not data.get("ok"):
        reason = ((data or {}).get("error") or {}).get("message") if isinstance(data, dict) else ""
        reason = reason or "; ".join(line.strip() for line in lines if line.startswith(("FAIL", "UNVERIFIED", "error")))
        raise AdapterError(f"comfy-forge workflow exited {result['returncode']}: {reason or _tail(result)}")
    files = [Path(str(item)) for item in data.get("files") or []]
    if any(not item.is_file() or not item.resolve().is_relative_to(out_dir.resolve()) for item in files):
        raise AdapterError("comfy-forge workflow reported a file that is not in the assigned folder")
    data["files"] = files
    return data


def comfy_model3d(root: Path, url: str, image: Path, out_dir: Path, variant: str = "", name: str = "",
                  seed: int | None = None, timeout: float = 3600) -> dict:
    """Run comfy-forge's `TOOLS/model3d.py generate` (stdlib only, so
    AssetForge's own interpreter runs it) on one picture and return its
    closing JSON line with the written model. The backend is the one
    AssetForge reached, so the tool is told not to start another."""
    script = root / "TOOLS" / "model3d.py"
    out_dir.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, str(script), "generate", *(["--variant", variant] if variant else []), "--image", str(image),
               "--url", url, "--no-start", "--out", str(out_dir), "--timeout", str(int(timeout))]
    if name:
        command += ["--name", name]
    if seed is not None:
        command += ["--seed", str(int(seed))]
    result = run(command, timeout=timeout + 120, cwd=root)
    if result.get("timed_out"):
        raise AdapterError(f"comfy-forge model3d timed out after {timeout:g}s")
    lines = [line for line in (result.get("stdout") or "").splitlines() if line.strip()]
    if result["returncode"] != 0:
        reason = "; ".join(line.strip() for line in lines if line.startswith(("FAIL", "UNVERIFIED", "error")))
        raise AdapterError(f"comfy-forge model3d exited {result['returncode']}: {reason or _tail(result)}")
    data = None
    for line in reversed(lines):
        if line.lstrip().startswith("{"):
            try:
                data = json.loads(line)
            except ValueError:
                data = None
            break
    if not isinstance(data, dict):
        raise AdapterError(f"comfy-forge model3d printed no result line: {_tail(result)}")
    named = data.get("model") or next((item for item in data.get("files") or [] if str(item).lower().endswith(".glb")), None)
    if not named:
        raise AdapterError("comfy-forge model3d wrote no .glb (a splat-only variant is not a game mesh)")
    model = Path(str(named))
    try:
        inside = model.is_file() and model.resolve().is_relative_to(out_dir.resolve())
    except OSError:
        inside = False
    if not inside:
        raise AdapterError(f"comfy-forge model3d reported a model that is not in the assigned folder: {named}")
    data["model"] = model
    data["command"] = command
    return data


def comfykit_images(out_dir: Path) -> list[Path]:
    if not out_dir.exists():
        return []
    files = [item for item in out_dir.iterdir() if item.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")]
    return sorted(files, key=lambda item: (item.stat().st_mtime, item.name))


def img2threejs_probe(root: Path, image: Path, out_json: Path, timeout: float = 120) -> dict:
    script = root / "forge" / "stage1_intake" / "probe_image.py"
    command = [sys.executable, str(script), str(image), "--out", str(out_json)]
    result = run(command, timeout=timeout, cwd=root)
    result["command"] = command
    if result.get("timed_out"):
        raise AdapterError(f"img2threejs probe timed out after {timeout:g}s")
    if result["returncode"] != 0:
        raise AdapterError(f"img2threejs probe exited {result['returncode']}: {_tail(result)}")
    if not out_json.exists():
        raise AdapterError("img2threejs probe wrote no JSON")
    try:
        data = read_json(out_json)
    except ValueError as exc:
        raise AdapterError(f"img2threejs probe output is not JSON: {exc}") from exc
    return data


PASS_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def img2threejs_codegen(root: Path, spec: Path, out_path: Path, timeout: float = 120,
                        pass_id: str = "", blocked_report: Path | None = None) -> dict:
    """Run the upstream deterministic spec-to-Three.js generator. This consumes
    an ObjectSculptSpec; it does not perform image reconstruction.

    img2threejs 2.x refuses a spec that fails its strict-quality gate (exit 2)
    and writes a BLOCKED report; that report is kept and summarised here so the
    agent sees what to refine instead of the tail of a JSON dump."""
    script = root / "forge" / "stage3_build" / "generate_threejs_factory.py"
    if not script.exists():
        raise AdapterError(f"img2threejs code generator is missing: {script}")
    if pass_id and not PASS_ID.match(pass_id):
        raise AdapterError(f"pass must be a build pass id such as blockout-pass, not {pass_id!r}")
    # Older releases lack some flags; ask the script instead of pinning a version.
    try:
        declared = script.read_text(encoding="utf-8", errors="replace")
    except OSError:
        declared = ""
    if pass_id and "--pass-id" not in declared:
        raise AdapterError("this img2threejs has no --pass-id; update it to 2.0 or later, or leave pass empty")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, str(script), str(spec), "--out", str(out_path)]
    if "--force" in declared:
        command.append("--force")
    if pass_id:
        command += ["--pass-id", pass_id]
    if blocked_report is not None and "--blocked-report" in declared:
        blocked_report.parent.mkdir(parents=True, exist_ok=True)
        if blocked_report.exists():
            blocked_report.unlink()
        command += ["--blocked-report", str(blocked_report)]
    result = run(command, timeout=timeout, cwd=root)
    result["command"] = command
    if result.get("timed_out"):
        raise AdapterError(f"img2threejs codegen timed out after {timeout:g}s")
    if result["returncode"] != 0:
        blocked = _img2threejs_blocked(blocked_report, result.get("stdout") or "")
        if blocked:
            raise AdapterError(blocked)
        raise AdapterError(f"img2threejs codegen exited {result['returncode']}: {(result['stderr'] or result['stdout'])[-800:]}")
    if not out_path.exists() or out_path.stat().st_size < 500:
        raise AdapterError("img2threejs codegen reported success but wrote no usable TypeScript")
    return result


def _img2threejs_blocked(report: Path | None, stdout: str) -> str:
    """One readable line from a strict-quality BLOCKED report, or ''."""
    data = None
    if report is not None and report.is_file():
        try:
            data = read_json(report)
        except ValueError:
            data = None
    if data is None:
        try:
            data = _json_tail(stdout)
        except Exception:
            return ""
    if not isinstance(data, dict):
        return ""
    failures = [str(item) for item in (data.get("cause") or data.get("failures") or []) if item]
    if not failures and str(data.get("status", "")).upper() != "BLOCKED":
        return ""
    shown = "; ".join(failures[:3]) + (f"; and {len(failures) - 3} more" if len(failures) > 3 else "")
    where = f" Report: {report}." if report is not None and report.is_file() else ""
    step = data.get("nextAction") or "refine the spec and run again"
    return (f"img2threejs blocked the spec at its strict-quality gate ({len(failures)} problem"
            f"{'' if len(failures) == 1 else 's'}): {shown or 'see the report'}. Next: {step}.{where}")


def _json_tail(text: str) -> dict:
    """The upstream runner prints one JSON object; trim accidental banner noise."""
    text = (text or "").strip()
    if not text:
        raise AdapterError("blender-skills wrote no JSON result")
    try:
        data = json.loads(text)
    except ValueError:
        data = None
        for line in reversed(text.splitlines()):
            try:
                data = json.loads(line)
                break
            except ValueError:
                continue
        if data is None:
            raise AdapterError(f"blender-skills returned non-JSON output: {text[-500:]}")
    if not isinstance(data, dict):
        raise AdapterError("blender-skills returned a non-object JSON result")
    return data


def blender_skills_exec(provider: dict, blender: dict, script: Path, args: list[str],
                        blend: Path | None = None, timeout: float = 600,
                        cwd: Path | str | None = None) -> tuple[dict, dict]:
    """Run one upstream skill script through blender-core's headless launcher.

    The owner keeps the skill scripts and Blender discovery; AssetForge supplies
    the executable it already verified and parses the JSON contract.
    """
    script = Path(script)
    if not script.is_file():
        raise AdapterError(f"blender-skills script is missing: {script}")
    details = provider.get("details") or {}
    runner = Path(details.get("skills_dir") or "") / "blender-core" / "scripts" / "run_in_blender.py"
    if not runner.is_file():
        raise AdapterError(f"blender-skills headless runner is missing: {runner}")
    command = [sys.executable, str(runner)]
    if blend:
        command += ["--blend", str(blend)]
    command += [str(script), "--"] + [str(item) for item in args]
    # blender-skills 1.3.5+ undoes Git Bash path conversion when MSYSTEM is set. This
    # argument list never went through MSYS, so an inherited MSYSTEM would only
    # rewrite a genuine "/name" argument; an empty value switches that off.
    result = run(command, timeout=timeout, cwd=cwd, env=blender_env({"BLENDER_EXE": str(blender["path"]), "MSYSTEM": ""}))
    result["command"] = command
    if result.get("timed_out"):
        raise AdapterError(f"blender-skills script timed out after {timeout:g}s")
    if result["returncode"] != 0:
        raise AdapterError(
            f"blender-skills script exited {result['returncode']}: "
            f"{(result['stderr'] or result['stdout'])[-800:]}"
        )
    data = _json_tail(result.get("stdout", ""))
    if data.get("ok") is False:
        raise AdapterError(f"blender-skills script failed: {data.get('error') or data}")
    return data, result


def _tail(result: dict, size: int = 800) -> str:
    return (result.get("stderr") or result.get("stdout") or "")[-size:]


def teardown_build(node: Path, root: Path, sim_dir: Path, out_dir: Path, timeout: float = 300) -> tuple[Path, dict]:
    """Bundle one teardown sim folder (main.js plus its imports) into a single
    offline HTML page with upstream `sims/build.mjs`. TEARDOWN_OUT keeps every
    write inside the asset; the teardown checkout is only read."""
    script = root / "sims" / "build.mjs"
    if not script.is_file():
        raise AdapterError(f"teardown build script is missing: {script}")
    out_dir.mkdir(parents=True, exist_ok=True)
    command = [str(node), str(script), str(sim_dir)]
    result = run(command, timeout=timeout, cwd=out_dir, env={"TEARDOWN_OUT": str(out_dir)})
    result["command"] = command
    if result.get("timed_out"):
        raise AdapterError(f"teardown build timed out after {timeout:g}s")
    if result["returncode"] != 0:
        raise AdapterError(f"teardown build exited {result['returncode']}: {_tail(result)}")
    page = out_dir / "dist" / f"{sim_dir.name}.html"
    if not page.is_file() or page.stat().st_size < 1000:
        raise AdapterError(f"teardown build reported success but wrote no page at {page.name}")
    return page, result


NOT_A_FILM_PAGE = ("teardown-film needs a film page (upstream's `<machine>-film`, built on the kit runtime), "
                   "not a `-live` page driven by hand")


def teardown_capture(node: Path, root: Path, name: str, out_dir: Path, target: Path, args: list[str],
                     ffmpeg: str | None = None, timeout: float = 1800) -> dict:
    """Render a built sim with upstream `sims/capture.mjs` in headless Chromium:
    an mp4 when `target` ends in .mp4, a labelled review sheet for .png."""
    script = root / "sims" / "capture.mjs"
    if not script.is_file():
        raise AdapterError(f"teardown capture script is missing: {script}")
    target.parent.mkdir(parents=True, exist_ok=True)
    page = out_dir / "dist" / f"{name}.html"
    if page.is_file() and not re.search(r"\bSIM\b", page.read_text(encoding="utf-8", errors="replace")):
        # capture would open the browser and wait 60 s for an object no script here publishes.
        raise AdapterError(f"{name} never publishes window.SIM; {NOT_A_FILM_PAGE}")
    env = {"TEARDOWN_OUT": str(out_dir)}
    if ffmpeg:
        env["FFMPEG"] = ffmpeg
    command = [str(node), str(script), name, "--out", str(target), *args]
    # Nothing the capture starts is meant to outlive it: a headless Chromium
    # still closing after node exits would keep out_dir busy.
    result = run(command, timeout=timeout, cwd=out_dir, env=env, end_tree=True)
    result["command"] = command
    if result.get("timed_out"):
        raise AdapterError(f"teardown capture timed out after {timeout:g}s")
    if result["returncode"] != 0:
        output = (result.get("stdout") or "") + (result.get("stderr") or "")
        if "Executable doesn't exist" in output:
            raise AdapterError(
                "Playwright's Chromium is not installed for teardown; run `npx playwright install chromium` "
                f"in {root}"
            )
        if "waitForFunction" in output and "Timeout" in output:
            raise AdapterError(f"the page never reported window.SIM.ready; {NOT_A_FILM_PAGE}")
        raise AdapterError(f"teardown capture exited {result['returncode']}: {_tail(result)}")
    if not target.is_file() or target.stat().st_size < 1000:
        raise AdapterError(f"teardown capture reported success but wrote no {target.suffix} file")
    return result


def godot_terrain_sample(provider: dict, size: int, cell_m: float, layers: list[dict], out_dir: Path,
                         timeout: float = 300) -> dict:
    """Sample FastNoiseLite layers (terrain_generate.gd) into `<out_dir>/<layer>.f32` files:
    little-endian float32, size x size, row = +Z. Returns the AF_RESULT payload plus `files`."""
    out_dir.mkdir(parents=True, exist_ok=True)
    files = {}
    for layer in layers:
        files[layer["name"]] = out_dir / f"noise-{layer['name']}.f32"
        layer["out"] = str(files[layer["name"]])
    with GodotProject(provider, "AssetForge terrain", prefix="assetforge-terrain-") as project:
        settings = project.add("settings.json", json.dumps({"size": size, "cell_m": cell_m, "layers": layers}))
        res = project.add_script("terrain_generate.gd")
        result = project.script(res, [str(settings)], timeout=timeout, what="Godot terrain sampling")
        result["engine_errors"] = project.errors[:20]
    for name, path in files.items():
        if not path.is_file() or path.stat().st_size != size * size * 4:
            raise AdapterError(f"Godot terrain sampling wrote no full {name} layer ({path.name})")
    result["files"] = files
    result["engine"] = "godot"
    result["engine_version"] = provider.get("version")
    return result


# Terrain3D's own ERROR when no camera is in the tree (headless runs have none); harmless.
TERRAIN3D_BENIGN = ("Cannot find clipmap target or active camera",)


def terrain3d_build(provider: dict, addon: Path, heights_f32: Path, control_u32: Path, out_folder: Path, *,
                    size: int, region_size: int, spacing: float, origin: list[float], probes: list[list[int]],
                    scene_text: str, folder: str, timeout: float = 300) -> dict:
    """Import heights (float32 metres) and a control map (uint32) into Terrain3D region files
    in a throwaway project with the addon, write the scene, then load that scene in a second
    Godot process and read heights and control ids back at the probe points.

    `out_folder` receives `data/*.res` and `terrain.tscn` (the folder a user copies to
    res://<folder>)."""
    with GodotProject(provider, "AssetForge Terrain3D", prefix="assetforge-t3d-") as project:
        project.add_tree("addons/terrain_3d", addon)
        project.import_assets(timeout=timeout, what="the Terrain3D addon")
        data_dir = project.work / folder / "data"
        settings = project.add("t3d.json", json.dumps({
            "size": size, "region_size": region_size, "vertex_spacing": spacing, "origin": origin,
            "heights": str(heights_f32), "control": str(control_u32), "data_dir": str(data_dir), "probes": probes}))
        written = project.script(project.add_script("terrain3d_import.gd"), [str(settings)], timeout=timeout,
                                 what="Terrain3D import")
        project.add(f"{folder}/terrain.tscn", scene_text)
        probe_file = project.add("probes.json", json.dumps({"origin": origin, "vertex_spacing": spacing,
                                                            "probes": probes}))
        before = len(project.errors)
        loaded = project.script(project.add_script("terrain3d_load.gd"),
                                [f"res://{folder}/terrain.tscn", str(probe_file)], timeout=timeout,
                                what="Terrain3D scene load")
        load_errors = [line for line in project.errors[before:] if not any(text in line for text in TERRAIN3D_BENIGN)]
        if out_folder.exists():
            shutil.rmtree(out_folder)
        shutil.copytree(project.work / folder, out_folder)
        errors = [line for line in project.errors if not any(text in line for text in TERRAIN3D_BENIGN)]
    return {"written": written, "loaded": loaded, "load_errors": load_errors[:20], "engine_errors": errors[:20],
            "engine": "godot", "engine_version": provider.get("version")}
