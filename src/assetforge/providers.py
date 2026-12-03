"""External provider detection.

A provider is an optional tool that AssetForge delegates to. Detection is
read-only: nothing is installed, launched or configured here. Missing providers
are reported with a reason and a capability list, never silently replaced.
"""

from __future__ import annotations

import contextvars
import copy
import glob
import importlib.metadata
import os
import re
import shutil
import sys
from contextlib import contextmanager
from pathlib import Path

from .util import first_line, read_json, run
from . import blenderskills
from . import gimp

MARKERS = {
    "comfy-forge": ("TOOLS/image-stack.ps1", "presets/presets.json"),
    "img2threejs": ("SKILL.md", "forge/stage1_intake/probe_image.py"),
    "blender-skills": ("skills/blender-core/SKILL.md", "skills/blender-asset-qa/SKILL.md"),
    "teardown": ("SKILL.md", "paths.mjs", "sims/build.mjs"),
}


def _env_path(name: str):
    value = os.environ.get(name)
    return Path(value).expanduser() if value else None


def _declared_roots(project=None) -> list[Path]:
    roots: list[Path] = []
    for chunk in os.environ.get("ASSETFORGE_ROOTS", "").split(os.pathsep):
        if chunk.strip():
            roots.append(Path(chunk).expanduser())
    profile = Path.home() / ".uabs" / "profile" / "TOOL-ROOTS.txt"
    if profile.exists():
        try:
            for line in profile.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    roots.append(Path(line).expanduser())
        except OSError:
            pass
    if project is not None:
        for value in (project.data.get("integrations") or {}).get("roots", []):
            roots.append(Path(value).expanduser())
    return [item for item in roots if item.exists()]


def _looks_like(path: Path, name: str) -> bool:
    return path.is_dir() and all((path / marker).exists() for marker in MARKERS[name])


def _breadth_first(roots: list[Path], name: str, depth: int = 3, limit: int = 400) -> Path | None:
    """Bounded search for an owner folder. Handles a moved checkout without
    walking an entire drive."""
    seen = 0
    level = list(roots)
    for _ in range(depth):
        nxt = []
        for parent in level:
            try:
                children = list(parent.iterdir())
            except OSError:
                continue
            for child in children:
                if not child.is_dir() or child.name.startswith("."):
                    continue
                seen += 1
                if seen > limit:
                    return None
                if _looks_like(child, name):
                    return child
                nxt.append(child)
        level = nxt
    return None


def explicit_problem(name: str, env: str) -> str:
    """Reason text when the selecting variable is set but points at the wrong
    folder. A set variable is a decision; it is reported, not bypassed."""
    explicit = _env_path(env)
    if explicit is None or _looks_like(explicit, name):
        return ""
    return f"{env} does not contain {' and '.join(MARKERS[name])}: {explicit}"


def find_owner(name: str, project=None, defaults: tuple[Path, ...] = (), env: str | None = None) -> Path | None:
    explicit = _env_path(env) if env else None
    if explicit:
        # No silent fallback to another copy when the variable is wrong.
        return explicit if _looks_like(explicit, name) else None
    if project is not None:
        configured = (project.data.get("integrations") or {}).get(name.replace("-", "_"))
        if configured:
            candidate = Path(str(configured)).expanduser()
            if _looks_like(candidate, name):
                return candidate
    for candidate in defaults:
        if _looks_like(candidate, name):
            return candidate
    return _breadth_first(_declared_roots(project), name)


def _version_file(root: Path) -> str | None:
    path = root / "VERSION"
    if path.exists():
        try:
            return path.read_text(encoding="utf-8").strip().splitlines()[0]
        except OSError:
            return None
    # Skill owners such as img2threejs carry the release in SKILL.md frontmatter.
    skill = root / "SKILL.md"
    if skill.is_file():
        try:
            head = skill.read_text(encoding="utf-8-sig")[:2000]
        except OSError:
            return None
        if head.startswith("---"):
            match = re.search(r"^version:\s*[\"']?([^\"'\s]+)", head.split("\n---", 1)[0], re.M)
            if match:
                return match.group(1)
    return None


def _version_key(text: str | None) -> tuple:
    """Sort key for a release number such as 2.0.1 or 2.1.0-beta.1; unknown sorts first."""
    match = re.match(r"(\d+)\.(\d+)(?:\.(\d+))?(-.+)?", text or "")
    if not match:
        return (-1,)
    major, minor, patch, pre = match.groups()
    # A prerelease sorts before its release.
    return (int(major), int(minor), int(patch or 0), 0 if pre else 1)


def _img2threejs_homes(home: Path) -> list[Path]:
    """Where an img2threejs install can be. `npx img2threejs install` keeps one
    checkout per commit under ~/.img2threejs/releases and links it into each
    agent host; a host may hold only a pointer skill without the tool."""
    homes = [
        home / ".hermes" / "skills" / "img2threejs",
        home / ".agents" / "skills" / "img2threejs",
        home / ".claude" / "skills" / "img2threejs",
        home / ".img2",
    ]
    releases = home / ".img2threejs" / "releases"
    try:
        homes += sorted(child / "img2threejs" for child in releases.iterdir() if child.is_dir())
    except OSError:
        pass
    return homes


def _newest_first(candidates: list[Path], name: str) -> tuple[Path, ...]:
    """Valid installs, newest release first, so an old copy in one agent host
    does not win over the current one in another."""
    valid = [path for path in candidates if _looks_like(path, name)]
    # sorted() is stable: equal versions keep the host order above.
    return tuple(sorted(valid, key=lambda path: _version_key(_version_file(path)), reverse=True))


def _skill_pointers(candidates: list[Path], name: str) -> list[dict]:
    """Skill folders that carry SKILL.md but not the tool. An agent host that
    loads one of these gets instructions without the pipeline behind them."""
    found = []
    for path in candidates:
        if (path / "SKILL.md").is_file() and not _looks_like(path, name):
            found.append({"path": str(path), "version": _version_file(path)})
    return found


def _pointer_note(pointers: list[dict], current: str | None) -> str:
    stale = [item for item in pointers if current and item["version"] and _version_key(item["version"]) < _version_key(current)]
    if not stale:
        return ""
    names = ", ".join(f"{item['path']} ({item['version']})" for item in stale)
    return (f"a pointer skill older than the installed {current} is in an agent host: {names}. "
            "An agent that loads it reads old instructions; refresh it from its owner, or link the host to the installed release")


def _is_profile_wrapper(path: Path) -> bool:
    """A `blender.bat` that starts a Hermes profile is not Blender.

    Hermes writes one wrapper per profile, named after the profile, into a folder
    on PATH. Probing it would start a chat client and wait for the timeout.
    """
    if path.suffix.lower() not in (".bat", ".cmd"):
        return False
    try:
        if path.stat().st_size > 2048:
            return False
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return bool(re.search(r"(?im)^\s*@?\s*hermes(?:\.exe)?\s+-p\s+\S+", text))


def _steam_libraries() -> list[Path]:
    """Every Steam library on this PC, not only the default one."""
    if os.name != "nt":
        return []
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            steam = Path(str(winreg.QueryValueEx(key, "SteamPath")[0]))
    except (OSError, ImportError):
        return []
    libraries = [steam]
    try:
        text = (steam / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="replace")
        libraries += [Path(match.replace("\\\\", "\\")) for match in re.findall(r'"path"\s+"([^"]+)"', text)]
    except OSError:
        pass
    return libraries


def _uninstall_locations(pattern: str) -> list[Path]:
    """Install folders the Windows uninstall registry records for a product."""
    if os.name != "nt":
        return []
    try:
        import winreg
    except ImportError:
        return []
    found = []
    for hive, sub in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                      (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                      (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")):
        try:
            root = winreg.OpenKey(hive, sub)
        except OSError:
            continue
        with root:
            for index in range(winreg.QueryInfoKey(root)[0]):
                try:
                    with winreg.OpenKey(root, winreg.EnumKey(root, index)) as key:
                        name = str(winreg.QueryValueEx(key, "DisplayName")[0])
                        where = str(winreg.QueryValueEx(key, "InstallLocation")[0]).strip('"')
                except OSError:
                    continue
                if where and re.search(pattern, name, re.I):
                    found.append(Path(where))
    return found


BLENDER_SEARCHED = ("BLENDER_EXE, BLENDER, PATH, the Blender Foundation folders, the uninstall registry, "
                    "every Steam library and the declared tool roots")


def blender_candidates(project=None) -> list[Path]:
    """Where Blender may be, most explicit first. Nothing is run here."""
    candidates: list[Path] = []

    def add(value) -> None:
        if not value:
            return
        path = Path(value)
        if path not in candidates and not _is_profile_wrapper(path):
            candidates.append(path)

    add(_env_path("BLENDER_EXE"))
    add(_env_path("BLENDER"))
    add(shutil.which("blender"))
    for variable in ("ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(variable)
        if base:
            folder = Path(base) / ("Programs" if variable == "LOCALAPPDATA" else "") / "Blender Foundation"
            for found in sorted(folder.glob("*/blender.exe"), reverse=True):
                add(found)
    for folder in _uninstall_locations(r"^blender\b"):
        add(folder / "blender.exe")
    for library in _steam_libraries():
        add(library / "steamapps" / "common" / "Blender" / "blender.exe")
    for root in _declared_roots(project):
        for pattern in ("blender*/blender.exe", "*/blender*/blender.exe", "*/*/blender*/blender.exe"):
            for found in sorted(root.glob(pattern), reverse=True):
                add(found)
    return candidates


def _program_candidates(env_names, names, patterns=(), extra=()) -> list[Path]:
    """Places a command-line program may be, most explicit first. Nothing is run."""
    found: list[Path] = []

    def add(value) -> None:
        if value:
            path = Path(value)
            if path not in found and not _is_profile_wrapper(path):
                found.append(path)

    for name in env_names:
        add(_env_path(name))
    for name in names:
        add(shutil.which(name))
    for pattern in patterns:
        expanded = os.path.expandvars(pattern)
        if "%" in expanded or "$" in expanded:
            continue        # the variable is not set on this system
        # A console build prints to the terminal; prefer it, then the newest name.
        for hit in sorted(glob.glob(expanded), key=lambda item: ("console" in item.lower(), item), reverse=True):
            add(hit)
    for value in extra:
        add(value)
    return found


def _probe_version(candidates, args, pattern):
    """(path, version) of the first candidate whose own output names a version."""
    for candidate in candidates:
        if not candidate.is_file():
            continue
        result = run([candidate, *args], timeout=25)
        match = re.search(pattern, f"{result.get('stdout', '')}\n{result.get('stderr', '')}")
        if match:
            return candidate, match.group(1)
    return None, None


def _gimp_version(path: Path) -> str | None:
    """GIMP's version, read from its console build when one sits beside it.

    `gimp.exe --version` prints the same string but flashes a GUI process on
    Windows; `gimp-console-<version>.exe` is the same binary without a window.
    """
    console = path.with_name(
        path.name.replace("gimp-3.2", "gimp-console-3.2")
        .replace("gimp-3.", "gimp-console-3.")
        .replace("gimp.exe", "gimp-console.exe")
    )
    for probe in (console, path):
        if not probe.is_file():
            continue
        result = run([probe, "--version"], timeout=25)
        match = re.search(r"version (\d+\.\d+(?:\.\d+)?)", f"{result.get('stdout', '')}\n{result.get('stderr', '')}")
        if match:
            return match.group(1)
    return None


def _gimp_supported(version: str) -> bool:
    """gimp-mcp targets GIMP 3.2's API; 3.0 is reported, not accepted."""
    match = re.match(r"(\d+)\.(\d+)", version)
    return bool(match) and (int(match.group(1)), int(match.group(2))) >= (3, 2)


def godot_candidates(project=None) -> list[Path]:
    extra = [library / "steamapps" / "common" / "Godot Engine" / "godot.windows.opt.tools.64.exe"
             for library in _steam_libraries()]
    for root in _declared_roots(project):
        for pattern in ("godot*/Godot*.exe", "*/godot*/Godot*.exe"):
            extra += sorted(root.glob(pattern), key=lambda item: ("console" in item.name.lower(), item.name), reverse=True)
    return _program_candidates(
        ("GODOT_EXE", "GODOT", "GODOT4"), ("godot", "godot4"),
        (r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\GodotEngine.GodotEngine*\Godot*.exe",
         r"%LOCALAPPDATA%\Programs\Godot\Godot*.exe", r"%ProgramFiles%\Godot\Godot*.exe"),
        extra)


def _blender_version(path: Path) -> tuple[str | None, str]:
    result = run([path, "--version"], timeout=25)
    combined = f"{result.get('stdout', '')}\n{result.get('stderr', '')}"
    match = re.search(r"Blender\s+(\d+\.\d+(?:\.\d+)?)", combined)
    if not match:
        reason = result.get("error") or first_line(combined) or "probe did not identify Blender"
        return None, reason[:200]
    return match.group(1), ""


def _gltf_transform(project):
    roots = []
    if project is not None:
        roots.append(project.root)
    roots.append(Path(__file__).resolve().parents[2])
    node = shutil.which("node")
    for root in roots:
        cli = root / ".tools" / "node_modules" / "@gltf-transform" / "cli" / "bin" / "cli.js"
        if cli.exists() and node:
            command = [node, str(cli)]
            # The package says its own version; starting Node to ask costs
            # most of a second on every run.
            try:
                version = str(read_json(cli.parent.parent / "package.json")["version"])
            except (OSError, ValueError, KeyError, TypeError):
                version = ""
            if version:
                return command, version, str(cli)
            result = run(command + ["--version"], timeout=25)
            if result["returncode"] == 0:
                return command, first_line(result["stdout"] + result["stderr"]), str(cli)
    # On Windows a global npm install is a .cmd shim; util.run launches those
    # through cmd.exe safely, so the shim counts.
    found = shutil.which("gltf-transform")
    if found:
        result = run([found, "--version"], timeout=25)
        if result["returncode"] == 0:
            return [str(found)], first_line(result["stdout"] + result["stderr"]), str(found)
    return None, None, None


def _official_validator(project):
    node = shutil.which("node")
    wrapper = Path(__file__).resolve().parent / "data" / "validate_glb.mjs"
    roots = [Path(__file__).resolve().parents[2]]
    if project is not None:
        roots.append(project.root)
    for root in roots:
        module = root / ".tools" / "node_modules" / "gltf-validator" / "index.js"
        if node and wrapper.exists() and module.exists():
            return {"node": node, "wrapper": str(wrapper), "module": str(module)}
    return None


def _comfy_state():
    # comfy-forge still keeps its state under the comfy-kit folder name.
    path = Path(os.environ.get("LOCALAPPDATA", "")) / "comfy-kit" / "anima-swarmui.json"
    if not path.exists():
        legacy = Path(os.environ.get("LOCALAPPDATA", "")) / "Ultimate-AI-Starter-Bundle" / "anima-swarmui.json"
        path = legacy if legacy.exists() else path
    if not path.exists():
        return {}
    try:
        data = read_json(path)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _pillow_version() -> str | None:
    try:
        return importlib.metadata.version("Pillow")
    except importlib.metadata.PackageNotFoundError:
        try:
            import PIL

            return getattr(PIL, "__version__", None)
        except ImportError:
            return None


_SNAPSHOT: contextvars.ContextVar = contextvars.ContextVar("assetforge_providers", default=None)


@contextmanager
def snapshot():
    """Detect providers once for everything inside the block (one CLI command
    or one recipe run) instead of re-probing every tool on each lookup.
    Detection runs about a dozen subprocesses; nested blocks share the outer one."""
    if _SNAPSHOT.get() is not None:
        yield
        return
    token = _SNAPSHOT.set({})
    try:
        yield
    finally:
        _SNAPSHOT.reset(token)


def detect(project=None) -> list[dict]:
    cache = _SNAPSHOT.get()
    if cache is None:
        return _detect(project)
    key = str(project.root) if project is not None else ""
    if key not in cache:
        cache[key] = _detect(project)
    return copy.deepcopy(cache[key])


def _detect(project=None) -> list[dict]:
    home = Path.home()
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    providers = []

    pillow = _pillow_version()
    providers.append({
        "id": "pillow",
        "title": "Pillow image processing",
        "kind": "python",
        "available": pillow is not None,
        "version": pillow,
        "path": None,
        "reason": "" if pillow else "Pillow is not installed for this Python",
        "capabilities": ["image.inspect", "image.resize", "image.convert", "image.thumbnail", "image.compare"],
    })

    node = shutil.which("node")
    node_version = None
    if node:
        result = run([node, "--version"], timeout=15)
        if result["returncode"] == 0:
            node_version = first_line(result["stdout"])
    providers.append({
        "id": "node",
        "title": "Node.js runtime",
        "kind": "runtime",
        "available": bool(node),
        "version": node_version,
        "path": node,
        "reason": "" if node else "Node.js is not on PATH",
        "capabilities": ["gltf-transform", "mcp"],
    })

    gtf, gtf_version, gtf_path = _gltf_transform(project)
    providers.append({
        "id": "gltf-transform",
        "title": "glTF-Transform CLI",
        "kind": "cli",
        "available": gtf is not None,
        "version": gtf_version,
        "path": gtf_path,
        "command": gtf,
        "reason": "" if gtf else "gltf-transform is not installed on PATH or in .tools",
        "capabilities": ["glb.optimize"],
    })

    validator = _official_validator(project)
    providers.append({
        "id": "gltf-validator",
        "title": "Khronos glTF Validator",
        "kind": "cli",
        "available": validator is not None,
        "version": None,
        "path": validator["wrapper"] if validator else None,
        "details": validator or {},
        "reason": "" if validator else "official validator package is not installed in .tools",
        "capabilities": ["glb.validate.official"],
    })

    candidates = blender_candidates(project)

    blender_path = None
    blender_version = None
    blender_reason = "Blender was not found (looked at " + BLENDER_SEARCHED + "); set BLENDER_EXE to blender.exe"
    for candidate in candidates:
        if not candidate.is_file():
            continue
        version, reason = _blender_version(candidate)
        if version:
            blender_path, blender_version = candidate, version
            break
        blender_reason = reason
    providers.append({
        "id": "blender",
        "title": "Blender (background)",
        "kind": "application",
        "available": blender_path is not None,
        "version": blender_version,
        "path": str(blender_path) if blender_path else None,
        "reason": "" if blender_path else blender_reason,
        "capabilities": ["blender.export_glb", "blender.headless"],
    })

    providers.append(blenderskills.describe(project))

    # comfy-kit was renamed comfy-forge (its 0.6.0). The old variable and
    # project key still select it; COMFY_FORGE_ROOT wins when both are set.
    comfy_env = "COMFY_FORGE_ROOT" if os.environ.get("COMFY_FORGE_ROOT") else "COMFY_KIT_ROOT"
    comfy = find_owner(
        "comfy-forge",
        project,
        defaults=(home / "comfy-forge", local / "comfy-forge", home / "comfy-kit", local / "comfy-kit"),
        env=comfy_env,
    )
    if comfy is None and project is not None and not os.environ.get(comfy_env):
        legacy = (project.data.get("integrations") or {}).get("comfy_kit")
        if legacy and _looks_like(Path(str(legacy)).expanduser(), "comfy-forge"):
            comfy = Path(str(legacy)).expanduser()
    presets = 0
    comfy_version = _version_file(comfy) if comfy else None
    if comfy:
        try:
            presets = len(read_json(comfy / "presets" / "presets.json"))
        except (OSError, ValueError):
            presets = 0
    state = _comfy_state() if comfy else {}
    music = bool(comfy and (comfy / "TOOLS" / "music.py").is_file())
    model3d = bool(comfy and (comfy / "TOOLS" / "model3d.py").is_file())
    providers.append({
        "id": "comfy-forge",
        "title": "comfy-forge (ComfyUI images, music and image to 3D)",
        "kind": "owner",
        "available": comfy is not None,
        "version": comfy_version,
        "path": str(comfy) if comfy else None,
        "reason": "" if comfy else (explicit_problem("comfy-forge", comfy_env)
                                    or "comfy-forge was not found; set COMFY_FORGE_ROOT or integrations.comfy_forge"),
        "capabilities": ["image.generate.delegated", "image.presets"] + (["music.generate.delegated"] if music else [])
                        + (["model3d.generate.delegated"] if model3d else []),
        "details": {"presets": presets, "music": music, "model3d": model3d, "swarmui": state.get("swarm_root") or state.get("swarmRoot")},
        "use": "comfy-generate, texture-generate and sprite-generate render through its SwarmUI (started for the job when it is down); "
               "audio-music renders ACE-Step 1.5 songs and comfy-3d builds a model from a picture through its ComfyUI"
               + ("" if music or not comfy else " (this comfy-forge has no TOOLS/music.py; update it to 0.8.0 or later)")
               + ("" if model3d or not comfy else " (this comfy-forge has no TOOLS/model3d.py; comfy-3d needs 0.11.0 or later)"),
    })

    img2_homes = _img2threejs_homes(home)
    img2 = find_owner("img2threejs", project, defaults=_newest_first(img2_homes, "img2threejs"), env="IMG2THREEJS_ROOT")
    img2_pointers = _skill_pointers(img2_homes, "img2threejs")
    providers.append({
        "id": "img2threejs",
        "title": "img2threejs skill",
        "kind": "skill",
        "available": img2 is not None,
        "version": _version_file(img2) if img2 else None,
        "path": str(img2) if img2 else None,
        "reason": "" if img2 else (
            explicit_problem("img2threejs", "IMG2THREEJS_ROOT")
            or "img2threejs was not found; clone https://github.com/img2threejs/img2threejs into a tool root, "
            "run `npx img2threejs install`, or set IMG2THREEJS_ROOT"
        ),
        "capabilities": ["image.probe", "image.reconstruct.agent"],
        "details": {"pointers": img2_pointers},
        "use": "img2threejs-probe reads a reference image; img2threejs-codegen turns an ObjectSculptSpec into a Three.js factory",
        "notice": _pointer_note(img2_pointers, _version_file(img2) if img2 else None),
    })

    godot_path, godot_version = _probe_version(godot_candidates(project), ["--version"], r"(\d+\.\d+(?:\.\d+)?)")
    providers.append({
        "id": "godot",
        "title": "Godot 4 (headless)",
        "kind": "application",
        "available": godot_path is not None,
        "version": godot_version,
        "path": str(godot_path) if godot_path else None,
        "reason": "" if godot_path else ("Godot 4 was not found (looked at GODOT_EXE, GODOT, PATH, the winget package folder, "
                                         "the Godot install folders, Steam and the declared tool roots); set GODOT_EXE"),
        "capabilities": ["godot.import_check", "godot.headless"],
        "use": "engine-check: import a GLB into a throwaway Godot project and load it",
    })

    # GIMP 3 through the gimp-mcp plug-in. The plug-in runs inside GIMP and
    # listens on a local port; a closed GIMP is a start-it message, not a
    # missing install, so availability is the program plus the plug-in file.
    gimp_candidates = _program_candidates(
        ("GIMP_EXE",), ("gimp-3.2.exe", "gimp-3.exe", "gimp.exe"),
        (r"%LOCALAPPDATA%\Programs\GIMP 3\bin\gimp-3.2.exe",
         r"%LOCALAPPDATA%\Programs\GIMP 3\bin\gimp-3.exe",
         r"%ProgramFiles%\GIMP 3\bin\gimp-3.2.exe",
         r"%ProgramFiles%\GIMP 3\bin\gimp-3.exe",
         r"%ProgramFiles%\GIMP 3\GIMP 3\bin\gimp-3.2.exe"),
    )
    gimp_exe = None
    gimp_version = None
    gimp_reason = ""
    for candidate in gimp_candidates:
        if not candidate.is_file():
            continue
        version = _gimp_version(candidate)
        if version and _gimp_supported(version):
            gimp_exe, gimp_version = candidate, version
            break
        if version:
            gimp_reason = f"GIMP {version} was found at {candidate}; gimp-mcp needs GIMP 3.2 or newer"
    gimp_folder = gimp.config_dir()
    gimp_plugin = gimp.plugin_installed(gimp_folder)
    gimp_port = gimp.configured_port(gimp_folder)
    gimp_live = gimp.server_running(gimp_port) if (gimp_exe and gimp_plugin) else False
    if not gimp_exe:
        gimp_reason = gimp_reason or (
            "GIMP 3 was not found (looked at GIMP_EXE, PATH, %LOCALAPPDATA%\\Programs\\GIMP 3 "
            "and %ProgramFiles%\\GIMP 3); install GIMP 3.2 or set GIMP_EXE")
    elif not gimp_plugin:
        where = str(gimp_folder) if gimp_folder else "GIMP's per-user config folder"
        gimp_reason = (f"the gimp-mcp plug-in is not installed in {where}; run "
                       "`uvx gimp-mcp-plugin@latest install-plugin` and restart GIMP")
    providers.append({
        "id": "gimp",
        "title": "GIMP 3 (gimp-mcp plug-in)",
        "kind": "application",
        "available": gimp_exe is not None and gimp_plugin,
        "version": gimp_version,
        "path": str(gimp_exe) if gimp_exe else None,
        "reason": gimp_reason,
        "capabilities": ["image.cutout.delegated", "image.text.delegated"],
        "details": {
            "config": str(gimp_folder) if gimp_folder else None,
            "plugin_installed": gimp_plugin,
            "plugin_version": gimp.plugin_version(gimp_folder) if gimp_plugin else None,
            "port": gimp_port,
            "server_running": gimp_live,
        },
        "mcp": "assetforge gimp-mcp",
        "use": "gimp-cutout and gimp-text edit a raster through the gimp-mcp plug-in's local server; "
               "a closed GIMP is started headless (gimp-console) for the job and ended afterwards",
    })

    ffmpeg_path, ffmpeg_version = _probe_version(
        _program_candidates(("FFMPEG_EXE", "FFMPEG"), ("ffmpeg",),
                            (r"%LOCALAPPDATA%\Microsoft\WinGet\Links\ffmpeg.exe",
                             r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg*\*\bin\ffmpeg.exe",
                             r"%ProgramFiles%\ffmpeg\bin\ffmpeg.exe")), ["-version"], r"ffmpeg version (\S+)")
    providers.append({
        "id": "ffmpeg",
        "title": "FFmpeg",
        "kind": "cli",
        "available": ffmpeg_path is not None,
        "version": ffmpeg_version,
        "path": str(ffmpeg_path) if ffmpeg_path else None,
        "reason": "" if ffmpeg_path else "ffmpeg is not on PATH; set FFMPEG_EXE or install it",
        "capabilities": ["media.convert", "media.frames_to_video", "audio.convert"],
        "use": "audio-* recipes trim, level and encode through it and measure loudness and true peak; teardown-film encodes its video through it; an agent also uses it for preview video from rendered frames",
    })

    magick_path, magick_version = _probe_version(
        _program_candidates(("MAGICK_EXE", "MAGICK"), ("magick",),
                            (r"%ProgramFiles%\ImageMagick-*\magick.exe",)), ["-version"], r"ImageMagick (\d+\.\d+\.\d+(?:-\d+)?)")
    providers.append({
        "id": "imagemagick",
        "title": "ImageMagick",
        "kind": "cli",
        "available": magick_path is not None,
        "version": magick_version,
        "path": str(magick_path) if magick_path else None,
        "reason": "" if magick_path else "magick is not on PATH; set MAGICK_EXE or install it",
        "capabilities": ["image.convert.formats", "image.montage", "image.dds"],
        "use": "image-prep format=dds writes DXT1/DXT5 textures with mipmaps through it; an agent also uses it for EXR, contact sheets (`magick montage`) and one-line conversions",
    })

    providers.append(_teardown(project, home, node))

    from . import audio  # audio imports util only; kept local to keep detect() import-light

    uses = {
        "speech": "audio-voice: Qwen3-TTS designs a voice from a description and clones it for every line; Dia speaks nonverbals like (laughs) (gasps); Whisper checks each take's words",
        "sfx": "audio-sfx: MOSS-SoundEffect v2 makes a sound from a text prompt; CLAP scores each take against the prompt",
        "kokoro": "audio-voice engine=kokoro: fast preset voices, CPU-capable",
    }
    for name in audio.RUNTIMES:
        state = audio.runtime_state(name)
        state["use"] = uses[name]
        providers.append(state)

    return providers


def _teardown(project, home: Path, node: str | None) -> dict:
    """teardown runs from its own checkout with its own npm dependencies
    (three, esbuild, playwright). AssetForge only calls its build and capture
    scripts; it never runs `npm install` for it."""
    root = find_owner(
        "teardown",
        project,
        defaults=(home / ".claude" / "skills" / "teardown", home / ".agents" / "skills" / "teardown"),
        env="TEARDOWN_ROOT",
    )
    reason = ""
    version = None
    revision = None
    if root is None:
        reason = explicit_problem("teardown", "TEARDOWN_ROOT") or (
            "teardown was not found; clone https://github.com/elvarofficial/teardown into a tool root "
            "and run `npm install` in it, or set TEARDOWN_ROOT"
        )
    else:
        try:
            version = read_json(root / "package.json").get("version")
        except (OSError, ValueError, AttributeError):
            version = None
        revision = blenderskills.revision(root)
        missing = [name for name in ("esbuild", "three") if not (root / "node_modules" / name / "package.json").is_file()]
        if missing:
            reason = f"teardown dependencies are not installed ({', '.join(missing)}); run `npm install` in {root}"
        elif not node:
            reason = "Node.js is not on PATH; teardown runs on Node 20 or newer"
    return {
        "id": "teardown",
        "title": "teardown (machine simulator pages)",
        "kind": "skill",
        "available": root is not None and not reason,
        "version": version,
        "path": str(root) if root else None,
        "reason": reason,
        "capabilities": ["presentation.page", "presentation.video", "presentation.review_sheet"],
        "use": "teardown-build bundles a simulator folder into one offline HTML page; teardown-film renders it to mp4 "
               "or a review sheet in headless Chromium (Playwright's browser, installed by `npx playwright install chromium` in the checkout)",
        "details": {"revision": revision, "license": "MIT"},
    }


ALIASES = {"comfy-kit": "comfy-forge"}


def get(provider_id: str, project=None) -> dict:
    provider_id = ALIASES.get(provider_id, provider_id)
    for item in detect(project):
        if item["id"] == provider_id:
            return item
    return {"id": provider_id, "title": provider_id, "available": False, "reason": "unknown provider"}


def tool_versions(project=None) -> dict:
    versions = {"python": sys.version.split()[0], "platform": sys.platform}
    for item in detect(project):
        if item["available"] and item.get("version"):
            versions[item["id"]] = item["version"]
    return versions
