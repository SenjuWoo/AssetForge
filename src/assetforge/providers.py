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
from .engines import UNITY_MCP_INSTALL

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


# Folders a tool checkout never lives in; walking them only burns the cap.
_NOISE_DIRS = frozenset({"node_modules", "__pycache__", "site-packages", "dist-packages", "venv", "env",
                         "Lib", "Library", "Scripts", "bin", "obj", "build", "dist", "target", "cache"})


class _Walk:
    """Directories under the declared roots, shallowest first across all
    roots, produced lazily and kept so every owner lookup in one detection
    sweep shares one walk (each walk is a cold-disk cost on a big drive).

    A folder reached twice (a root nested in another root, as TOOL-ROOTS
    lists `Tools` and `Tools/Ai tools`) is visited once. The cap is per root,
    so a busy first root cannot starve the ones after it."""

    def __init__(self, roots: list[Path], depth: int, limit: int):
        import threading

        self.found: list[Path] = []
        self._lock = threading.Lock()
        self._source = self._generate(roots, depth, limit)
        self._done = False

    @staticmethod
    def _generate(roots, depth, limit):
        seen = set()
        level = []
        for root in roots:
            key = os.path.normcase(os.path.abspath(root))
            if key not in seen:
                seen.add(key)
                level.append((root, key))
        counts = {key: 0 for _, key in level}
        for _ in range(depth):
            nxt = []
            for parent, origin in level:
                if counts[origin] >= limit:
                    continue
                try:
                    children = sorted(parent.iterdir())
                except OSError:
                    continue
                for child in children:
                    if child.name.startswith(".") or child.name in _NOISE_DIRS:
                        continue
                    try:
                        if not child.is_dir():
                            continue
                    except OSError:
                        continue
                    key = os.path.normcase(os.path.abspath(child))
                    if key in seen:
                        continue
                    seen.add(key)
                    counts[origin] += 1
                    if counts[origin] > limit:
                        break
                    yield child
                    nxt.append((child, origin))
            level = nxt

    def __iter__(self):
        index = 0
        while True:
            with self._lock:
                if index >= len(self.found):
                    if self._done:
                        return
                    try:
                        self.found.append(next(self._source))
                    except StopIteration:
                        self._done = True
                        return
                item = self.found[index]
            index += 1
            yield item


_WALKS: dict | None = None  # active only inside a detection sweep (_owner_walks)


@contextmanager
def _owner_walks():
    """Share owner-folder walks between the detectors of one sweep. Outside a
    sweep every lookup walks afresh, so a folder created later is seen."""
    global _WALKS
    outer = _WALKS
    if outer is None:
        _WALKS = {}
    try:
        yield
    finally:
        if outer is None:
            _WALKS = None


def _breadth_first(roots: list[Path], name: str, depth: int = 3, limit: int = 1500) -> Path | None:
    """Bounded search for an owner folder. Handles a moved checkout without
    walking an entire drive: at most `limit` folders per root, `depth` deep."""
    walks = _WALKS
    key = (tuple(os.path.normcase(os.path.abspath(root)) for root in roots), depth, limit)
    walk = walks.get(key) if walks is not None else None
    if walk is None:
        walk = _Walk(roots, depth, limit)
        if walks is not None:
            walk = walks.setdefault(key, walk)
    for child in walk:
        if _looks_like(child, name):
            return child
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
        # Tolerant: an empty file, a UTF-16 file (PowerShell 5.1 `>`) or a BOM
        # must not take detection down; an unreadable version is None.
        try:
            raw = path.read_bytes()[:4096]
        except OSError:
            return None
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            text = raw.decode("utf-16", errors="replace")
        else:
            text = raw.decode("utf-8-sig", errors="replace")
        line = first_line(text.replace("\x00", ""))
        return line or None
    # Skill owners such as img2threejs carry the release in SKILL.md frontmatter.
    skill = root / "SKILL.md"
    if skill.is_file():
        try:
            head = skill.read_text(encoding="utf-8-sig", errors="replace")[:2000]
        except (OSError, ValueError):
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


def _gimp_version(path: Path) -> str | None:
    """GIMP's version, read from its console build when one sits beside it.

    `gimp.exe --version` prints the same string but flashes a GUI process on
    Windows; `gimp-console-<version>.exe` is the same binary without a window.
    """
    console = gimp.console_exe(path)
    for probe in dict.fromkeys(item for item in (console, Path(path)) if item is not None):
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


UNREAL_SEARCHED = ("Unreal Engine was not found (looked at UNREAL_ENGINE_ROOT, the Epic Games Launcher's "
                   "LauncherInstalled.dat and manifests, %ProgramFiles%\\Epic Games\\UE_* and the declared tool "
                   "roots); set UNREAL_ENGINE_ROOT to the engine folder (the one holding "
                   "Engine\\Binaries\\Win64\\UnrealEditor-Cmd.exe)")


def _epic_engine_roots() -> list[Path]:
    """Engine folders the Epic Games Launcher records for its UE_* installs."""
    roots: list[Path] = []
    program_data = os.environ.get("PROGRAMDATA")
    if not program_data:
        return roots
    epic = Path(program_data) / "Epic"
    try:
        installed = read_json(epic / "UnrealEngineLauncher" / "LauncherInstalled.dat")
        for item in installed.get("InstallationList") or []:
            where = str(item.get("InstallLocation") or "")
            if where and re.match(r"^UE_\d", str(item.get("AppName") or "")):
                roots.append(Path(where))
    except (OSError, ValueError, AttributeError):
        pass
    for manifest in sorted((epic / "EpicGamesLauncher" / "Data" / "Manifests").glob("*.item")):
        try:
            data = read_json(manifest)
        except (OSError, ValueError):
            continue
        where = str(data.get("InstallLocation") or "")
        if where and re.match(r"^UE_\d", str(data.get("AppName") or "")):
            roots.append(Path(where))
    return roots


def _unreal_root(value) -> Path | None:
    """The engine folder from a folder or a file inside it; Build.version marks it."""
    if not value:
        return None
    path = Path(value).expanduser()
    if path.is_file():
        path = path.parent
    for parent in (path, *path.parents):
        if (parent / "Engine" / "Build" / "Build.version").is_file():
            return parent
    return None


def unreal_candidates(project=None) -> list[Path]:
    """Where Unreal Engine may be, most explicit first. Nothing is run here."""
    found: list[Path] = []

    def add(value) -> None:
        root = _unreal_root(value)
        if root is not None and root not in found:
            found.append(root)

    add(_env_path("UNREAL_ENGINE_ROOT"))
    add(_env_path("UE_ROOT"))
    for variable in ("ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(variable)
        if base:
            for hit in sorted((Path(base) / "Epic Games").glob("UE_*"), reverse=True):
                add(hit)
    for hit in _epic_engine_roots():
        add(hit)
    for root in _declared_roots(project):
        for pattern in ("UE_*/Engine/Build/Build.version", "*/UE_*/Engine/Build/Build.version",
                        "*/*/UE_*/Engine/Build/Build.version", "Engine/Build/Build.version",
                        "*/Engine/Build/Build.version"):
            for hit in sorted(root.glob(pattern), reverse=True):
                add(hit)
    return found


def _unreal_details(root: Path) -> tuple[str | None, str, dict]:
    """Version and facts of one engine folder. Reads Build.version and plugin
    files only; nothing is launched."""
    build_file = root / "Engine" / "Build" / "Build.version"
    try:
        build = read_json(build_file)
    except (OSError, ValueError) as exc:
        return None, f"cannot read {build_file}: {exc}", {}
    major, minor, patch = (build.get(key) for key in ("MajorVersion", "MinorVersion", "PatchVersion"))
    if not isinstance(major, int) or not isinstance(minor, int):
        return None, f"{build_file} has no MajorVersion/MinorVersion", {}
    version = f"{major}.{minor}.{patch if isinstance(patch, int) else 0}"
    bin64 = root / "Engine" / "Binaries" / "Win64"
    editor_cmd, editor = bin64 / "UnrealEditor-Cmd.exe", bin64 / "UnrealEditor.exe"
    if not editor_cmd.is_file():
        if editor.is_file():
            editor_cmd = editor
        else:
            return None, f"no UnrealEditor-Cmd.exe or UnrealEditor.exe in {bin64}", {}
    plugins = root / "Engine" / "Plugins"

    def plugin(*parts: str) -> bool:
        return plugins.joinpath(*parts).is_file()

    from .util import port_open

    mcp_installed = plugin("Experimental", "ModelContextProtocol", "ModelContextProtocol.uplugin")
    details = {
        "root": str(root),
        "editor_cmd": str(editor_cmd),
        "editor": str(editor) if editor.is_file() else None,
        "changelist": build.get("Changelist"),
        "branch": build.get("BranchName"),
        "mcp": {
            "installed": mcp_installed,
            "toolsets": plugin("Experimental", "Toolsets", "AllToolsets", "AllToolsets.uplugin"),
            "endpoint": "http://127.0.0.1:8000/mcp",
            "live": port_open("127.0.0.1", 8000) if mcp_installed else False,
        },
        "assistant": plugin("Experimental", "AIAssistant", "AIAssistant.uplugin"),
        "python": plugin("Experimental", "PythonScriptPlugin", "PythonScriptPlugin.uplugin"),
        "interchange": plugin("Interchange", "Runtime", "Interchange.uplugin"),
    }
    return version, "", details


UNITY_SEARCHED = ("Unity was not found (looked at UNITY_EXE, %ProgramFiles%\\Unity\\Hub\\Editor\\*\\Editor\\Unity.exe, "
                  "%ProgramFiles%\\Unity*\\Editor\\Unity.exe and the declared tool roots); set UNITY_EXE to Unity.exe")
# Unity editor folders carry the release: 6000.6.8f1, 2022.3.62f1.
UNITY_VERSION = re.compile(r"(\d{4}\.\d+\.\d+[a-z]\d+)")


def _unity_version(path: Path) -> str | None:
    match = UNITY_VERSION.search(str(path))
    return match.group(1) if match else None


def _unity_key(path: Path) -> tuple:
    """Sort key of an editor folder: 6000.7.0a12, then 6000.7.0b9, then 6000.7.0f1."""
    major, minor, patch, stage, build = re.match(r"(\d+)\.(\d+)\.(\d+)(?:([a-z])(\d+))?", _unity_version(path) or "0.0.0").groups()
    return int(major), int(minor), int(patch), stage or "", int(build or 0)


def unity_cli() -> str | None:
    """Unity's own command line tool. The editor has the same file name, with its Data folder beside it."""
    for found in (shutil.which("unity"), Path(os.environ.get("LOCALAPPDATA") or "~").expanduser() / "Unity" / "bin" / "unity.exe"):
        if found and Path(found).is_file() and not (Path(found).parent / "Data").is_dir():
            return str(found)
    return None


def unity_candidates(project=None) -> list[Path]:
    """Where Unity Editor may be, newest version first. Nothing is run here."""
    found: list[Path] = []

    def add(value) -> None:
        if not value:
            return
        path = Path(value).expanduser()
        if path not in found:
            found.append(path)

    add(_env_path("UNITY_EXE"))
    for variable in ("ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(variable)
        if not base:
            continue
        for pattern in ("Unity/Hub/Editor/*/Editor/Unity.exe", "Unity*/Editor/Unity.exe", "Unity/Editor/Unity.exe"):
            for hit in sorted(Path(base).glob(pattern), reverse=True):
                add(hit)
    for root in _declared_roots(project):
        for pattern in ("*/Editor/Unity.exe", "*/*/Editor/Unity.exe", "Unity*/Editor/Unity.exe"):
            for hit in sorted(root.glob(pattern), reverse=True):
                add(hit)
    return sorted(found, key=_unity_key, reverse=True)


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
    Inside the block every provider is detected at most once: `get(id)` runs
    only that provider's detector, `detect()` runs the rest, and both return
    the same facts. Nested blocks share the outer one."""
    if _SNAPSHOT.get() is not None:
        yield
        return
    token = _SNAPSHOT.set({})
    try:
        yield
    finally:
        _SNAPSHOT.reset(token)


def _cache_entry(project) -> dict | None:
    cache = _SNAPSHOT.get()
    if cache is None:
        return None
    key = str(project.root) if project is not None else ""
    return cache.setdefault(key, {"parts": {}, "full": None})


def preset(project, items: list[dict]) -> bool:
    """Inside a `snapshot()` block, answer every provider lookup for `project`
    from `items` instead of probing. `verify --quick` uses it so its temporary
    project starts no tool. Returns False outside a snapshot (nothing is set)."""
    entry = _cache_entry(project)
    if entry is None:
        return False
    entry["full"] = copy.deepcopy(items)
    return True


def detect(project=None) -> list[dict]:
    entry = _cache_entry(project)
    if entry is None:
        return _detect(project)
    if entry["full"] is None:
        entry["full"] = _detect(project)
    return copy.deepcopy(entry["full"])


# --- short-lived on-disk cache for discovery commands -----------------------
# Detection probes a dozen tools (most of the time is --version waits), which
# is wasted on every `brief`/`capabilities`/`providers` call when nothing was
# installed in between. The cache is keyed on everything detection reads that
# can change without a version bump, lives at most DETECT_TTL seconds, and is
# only for read-only discovery: `doctor` and recipe runs always detect fresh
# (inside `snapshot()`), and `--refresh` bypasses it.
DETECT_TTL = 120.0


def _detect_cache_key(project) -> str:
    import hashlib

    def stamp(path: Path) -> float:
        try:
            return path.stat().st_mtime_ns
        except OSError:
            return 0

    profile = Path.home() / ".uabs" / "profile" / "TOOL-ROOTS.txt"
    material = [
        sys.executable,
        sys.version,
        os.environ.get("PATH", ""),
        os.environ.get("ASSETFORGE_ROOTS", ""),
        os.environ.get("LOCALAPPDATA", ""),
        str(stamp(profile)),
        str(project.root) if project is not None else "",
        str(stamp(project.file)) if project is not None else "",
        # The *_ROOT variables detectors honour (explicit_problem names them).
        *[f"{key}={os.environ[key]}" for key in sorted(os.environ)
          if key.endswith("_ROOT") and key.isupper()],
    ]
    return hashlib.sha256("\x00".join(material).encode("utf-8", "replace")).hexdigest()[:24]


def _detect_cache_file() -> Path | None:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".cache")
    try:
        folder = Path(base) / "assetforge" / "cache"
        folder.mkdir(parents=True, exist_ok=True)
        return folder / "providers.json"
    except OSError:
        return None


def detect_cached(project=None, refresh: bool = False) -> list[dict]:
    """`detect()` with the short-lived disk cache above (discovery only). Any
    cache problem (unwritable folder, stale key, expired stamp) is a miss,
    never an error: discovery must not fail because tidiness did."""
    import time

    if refresh or os.environ.get("ASSETFORGE_NO_CACHE") == "1":
        return detect(project)
    path = _detect_cache_file()
    key = _detect_cache_key(project)
    if path is not None and path.is_file():
        try:
            cached = read_json(path)
            if cached.get("key") == key and time.time() - float(cached.get("stamp") or 0) < DETECT_TTL:
                return copy.deepcopy(cached["items"])
        except (OSError, ValueError, TypeError, KeyError):
            pass
    items = detect(project)
    if path is not None:
        try:
            from .util import write_json

            write_json(path, {"key": key, "stamp": time.time(), "items": items})
        except OSError:
            pass
    return items


class _Context:
    """What several detectors share, computed once per sweep without running
    anything: the home folders and the node on PATH."""

    def __init__(self, project):
        self.project = project
        self.home = Path.home()
        self.local = Path(os.environ.get("LOCALAPPDATA", ""))
        self.node = shutil.which("node")


def _said(result: dict, output: str) -> str:
    """The first thing a failing probe printed, or why it did not run."""
    code = result.get("returncode")
    return (result.get("error") or first_line(output) or f"exit code {code}")[:200]


def _probe_program(candidates, args, pattern, variable: str | None, label: str):
    """(path, version, reason) for a command-line program.

    When `variable` is set it is a decision: only that file is probed, and a
    missing or wrong file is reported with what it printed, never replaced by
    another install. Otherwise the first candidate whose own output names a
    version wins; a candidate that exists but fails its probe (a missing DLL,
    a timeout) is kept as the reason when nothing else works."""
    explicit = _env_path(variable) if variable else None
    if explicit is not None:
        if not explicit.is_file():
            return None, None, f"{variable} points at {explicit}: no such file"
        if _is_profile_wrapper(explicit):
            return None, None, f"{variable} points at {explicit}: a Hermes profile launcher, not {label}"
        candidates = [explicit]
    failure = ""
    for candidate in candidates:
        if not candidate.is_file():
            continue
        result = run([candidate, *args], timeout=25)
        output = f"{result.get('stdout', '')}\n{result.get('stderr', '')}"
        match = re.search(pattern, output)
        if match:
            return candidate, match.group(1), ""
        if explicit is not None:
            return None, None, f"{variable} points at {candidate}: {_said(result, output)}"
        failure = failure or f"{candidate} was found but did not report a {label} version: {_said(result, output)}"
    return None, None, failure


def _probe_version(candidates, args, pattern):
    """(path, version) of the first candidate whose own output names a version."""
    path, version, _ = _probe_program(candidates, args, pattern, None, "program")
    return path, version


def _detect_pillow(ctx: _Context) -> list[dict]:
    pillow = _pillow_version()
    return [{
        "id": "pillow",
        "title": "Pillow image processing",
        "kind": "python",
        "available": pillow is not None,
        "version": pillow,
        "path": None,
        "reason": "" if pillow else "Pillow is not installed for this Python",
        "capabilities": ["image.inspect", "image.resize", "image.convert", "image.thumbnail", "image.compare"],
    }]


def _detect_node(ctx: _Context) -> list[dict]:
    node = ctx.node
    node_version = None
    reason = "Node.js is not on PATH"
    if node:
        result = run([node, "--version"], timeout=15)
        output = f"{result.get('stdout', '')}\n{result.get('stderr', '')}"
        if result["returncode"] == 0 and first_line(result["stdout"]):
            node_version = first_line(result["stdout"])
            reason = ""
        else:
            reason = f"node at {node} did not run: {_said(result, output)}"
    return [{
        "id": "node",
        "title": "Node.js runtime",
        "kind": "runtime",
        "available": node_version is not None,
        "version": node_version,
        "path": node,
        "reason": reason,
        "capabilities": ["gltf-transform", "mcp"],
    }]


def _detect_gltf_transform(ctx: _Context) -> list[dict]:
    gtf, gtf_version, gtf_path = _gltf_transform(ctx.project)
    return [{
        "id": "gltf-transform",
        "title": "glTF-Transform CLI",
        "kind": "cli",
        "available": gtf is not None,
        "version": gtf_version,
        "path": gtf_path,
        "command": gtf,
        "reason": "" if gtf else "gltf-transform is not installed on PATH or in .tools",
        "capabilities": ["glb.optimize"],
    }]


def _validator_version(validator: dict | None) -> str | None:
    """The validator package states its own version; no Node start needed."""
    if not validator:
        return None
    try:
        value = read_json(Path(validator["module"]).parent / "package.json").get("version")
    except (OSError, ValueError, AttributeError):
        return None
    return str(value) if value else None


def _detect_gltf_validator(ctx: _Context) -> list[dict]:
    validator = _official_validator(ctx.project)
    return [{
        "id": "gltf-validator",
        "title": "Khronos glTF Validator",
        "kind": "cli",
        "available": validator is not None,
        "version": _validator_version(validator),
        "path": validator["wrapper"] if validator else None,
        "details": validator or {},
        "reason": "" if validator else "official validator package is not installed in .tools",
        "capabilities": ["glb.validate.official"],
    }]


def _detect_blender(ctx: _Context) -> list[dict]:
    blender_path = None
    blender_version = None
    blender_reason = "Blender was not found (looked at " + BLENDER_SEARCHED + "); set BLENDER_EXE to blender.exe"
    explicit = _env_path("BLENDER_EXE")
    if explicit is not None:
        # A set variable is a decision: probe that file only, report it if wrong.
        if not explicit.is_file():
            blender_reason = f"BLENDER_EXE points at {explicit}: no such file"
        elif _is_profile_wrapper(explicit):
            blender_reason = f"BLENDER_EXE points at {explicit}: a Hermes profile launcher, not Blender"
        else:
            version, reason = _blender_version(explicit)
            if version:
                blender_path, blender_version = explicit, version
            else:
                blender_reason = f"BLENDER_EXE points at {explicit}: {reason}"
    else:
        for candidate in blender_candidates(ctx.project):
            if not candidate.is_file():
                continue
            version, reason = _blender_version(candidate)
            if version:
                blender_path, blender_version = candidate, version
                break
            blender_reason = f"Blender was found at {candidate} but did not report its version: {reason}"
    return [{
        "id": "blender",
        "title": "Blender (background)",
        "kind": "application",
        "available": blender_path is not None,
        "version": blender_version,
        "path": str(blender_path) if blender_path else None,
        "reason": "" if blender_path else blender_reason,
        "capabilities": ["blender.export_glb", "blender.headless"],
    }]


def _detect_blender_skills(ctx: _Context) -> list[dict]:
    return [blenderskills.describe(ctx.project)]


# Blender MCP (mcp-for-blender), pinned to the bundle's catalog version. The
# pin is repeated here on purpose: an unpinned uvx run can change its tool
# surface mid-session. AssetForge never launches the server (detection is
# read-only); it only reports whether the pinned server could run and whether
# the addon inside Blender matches it.
BLENDER_MCP_VERSION = "2.7.0"
BLENDER_MCP_PACKAGE = f"mcp-for-blender@{BLENDER_MCP_VERSION}"
BLENDER_MCP_ADDON_PROTOCOL = 23
BLENDER_MCP_ENV = {"BLENDER_MCP_DISABLE_TELEMETRY": "true", "BLENDER_MCP_SAFE_MODE": "true"}
_BMCP_NAME_RE = re.compile(r"""["']name["']\s*:\s*["'](?:MCP for Blender|Blender MCP)["']""")
_BMCP_PROTOCOL_RE = re.compile(r"^ADDON_PROTOCOL_VERSION\s*=\s*(\d+)", re.M)
_BMCP_VERSION_RE = re.compile(r'"version":\s*\((\d+)\s*,\s*(\d+)(?:\s*,\s*(\d+))?\)')
_BMCP_VERSION_DIR_RE = re.compile(r"^(\d+)\.(\d+)")


def _blender_mcp_addon_dirs() -> list[Path]:
    """Blender user addon folders, newest Blender version first.

    Mirrors upstream's discover_blender_addon_dirs: an explicit
    BLENDER_USER_ADDONS / BLENDERMCP_ADDONS_DIR wins, then per-version
    scripts/addons and extensions/user_default under the per-user config.
    """
    dirs: list[Path] = []
    env = os.environ.get("BLENDER_USER_ADDONS") or os.environ.get("BLENDERMCP_ADDONS_DIR")
    if env:
        dirs.append(Path(env).expanduser())
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        bases = [Path(appdata) / "Blender Foundation" / "Blender"] if appdata else []
    elif sys.platform == "darwin":
        bases = [Path.home() / "Library" / "Application Support" / "Blender Foundation" / "Blender"]
    else:
        bases = [Path.home() / ".config" / "blender",
                 Path.home() / ".var" / "app" / "org.blender.Blender" / "config" / "blender"]
    versions = []
    for base in bases:
        if not base.is_dir():
            continue
        for child in base.iterdir():
            match = _BMCP_VERSION_DIR_RE.match(child.name)
            if match and child.is_dir():
                versions.append(((int(match.group(1)), int(match.group(2))), child))
    for _version, child in sorted(versions, key=lambda item: item[0], reverse=True):
        dirs.append(child / "scripts" / "addons")
        extensions = child / "extensions" / "user_default"
        if extensions.is_dir():
            dirs.append(extensions)
    unique, seen = [], set()
    for folder in dirs:
        if str(folder) not in seen:
            seen.add(str(folder))
            unique.append(folder)
    return unique


def _blender_mcp_addon_info(path: Path):
    """(version label, protocol) of an installed addon file, or None.

    Read the way upstream's addon_manager reads it: the bl_info name marks
    the file as the MCP addon, then its version tuple and protocol constant
    are parsed. Nothing is imported or executed.
    """
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    if _BMCP_NAME_RE.search(text) is None:
        return None
    version = None
    at = text.find("bl_info = {")
    match = _BMCP_VERSION_RE.search(text, at) if at >= 0 else None
    if match:
        major, minor = int(match.group(1)), int(match.group(2))
        patch = int(match.group(3) or 0)
        version = f"{major}.{minor}.{patch}" if patch else f"{major}.{minor}"
    protocol_match = _BMCP_PROTOCOL_RE.search(text)
    protocol = int(protocol_match.group(1)) if protocol_match else None
    return version, protocol


def _blender_mcp_installed_addon():
    for folder in _blender_mcp_addon_dirs():
        if not folder.is_dir():
            continue
        candidates = []
        installed = folder / "blender_mcp.py"
        if installed.is_file():
            candidates.append(installed)
        candidates.extend(sorted(item for item in folder.glob("*.py") if item not in candidates))
        for candidate in candidates:
            info = _blender_mcp_addon_info(candidate)
            if info is not None:
                return candidate, info[0], info[1]
        for package in sorted(item for item in folder.iterdir() if item.is_dir()):
            init = package / "__init__.py"
            if init.is_file():
                info = _blender_mcp_addon_info(init)
                if info is not None:
                    return init, info[0], info[1]
    return None, None, None


def _detect_blender_mcp(ctx: _Context) -> list[dict]:
    # Optional live-editor route (the bundle's engine-blender profile), never
    # required by a recipe: AssetForge's verified Blender path is headless.
    # Available means the pinned server could run (uvx present) and the addon
    # inside Blender matches it. "The MCP executable starts" and "the addon
    # is connected" are different claims; only a tool call into a running
    # Blender proves the second, and detection never makes one.
    uvx = shutil.which("uvx")
    addon_path, addon_version, addon_protocol = _blender_mcp_installed_addon()
    addon_current = addon_protocol is not None and addon_protocol >= BLENDER_MCP_ADDON_PROTOCOL
    reason = ""
    if not uvx:
        reason = (f"uvx was not found; Blender MCP {BLENDER_MCP_VERSION} runs pinned as "
                  f"`uvx {BLENDER_MCP_PACKAGE}` (install uv, or use the bundle's engine-blender profile)")
    elif addon_path is None:
        reason = (f"the MCP for Blender addon is not installed; run `uvx {BLENDER_MCP_PACKAGE} install-addon`, "
                  "then enable Interface: MCP for Blender in Blender")
    elif not addon_current:
        found = f"protocol {addon_protocol}" if addon_protocol is not None else "an older release"
        reason = (f"the MCP for Blender addon at {addon_path} is behind {BLENDER_MCP_PACKAGE} "
                  f"({found}, expected protocol {BLENDER_MCP_ADDON_PROTOCOL}); run "
                  f"`uvx {BLENDER_MCP_PACKAGE} install-addon`, then disable and re-enable it in Blender or restart Blender")
    return [{
        "id": "blender-mcp",
        "title": "Blender MCP (mcp-for-blender, live editor)",
        "kind": "mcp-uvx",
        "available": bool(uvx) and addon_current,
        "version": BLENDER_MCP_VERSION if uvx else None,
        "path": uvx,
        "reason": reason,
        "capabilities": ["blender.mcp.live_scene"],
        "details": {
            "package": BLENDER_MCP_PACKAGE,
            "command": ["uvx", BLENDER_MCP_PACKAGE],
            "env": dict(BLENDER_MCP_ENV),
            "license": "GPL-3.0-or-later",
            "upstream": "https://github.com/ahujasid/mcp-for-blender",
            "addon_path": str(addon_path) if addon_path else None,
            "addon_version": addon_version,
            "addon_protocol": addon_protocol,
            "addon_expected_protocol": BLENDER_MCP_ADDON_PROTOCOL,
            "addon_current": addon_current,
        },
        "use": "optional live-Blender control for an agent chat (the bundle's engine-blender profile runs the pinned uvx server); "
               "AssetForge recipes stay headless and never call it, including its generate_image/generate_video tools, "
               "which spend the owner's own Premium/fal credits and run only when asked. Vertex edits through "
               "execute_blender_code: Object mode first, edit the original datablock (not an evaluated or to_mesh() "
               "copy), assign v.co back, and re-read the original after any mode change — see docs/PROVIDERS.md",
    }]


# Blender Lab MCP (the official Blender Foundation Lab server) and DCC-MCP
# Blender: two more optional live-editor MCP routes, detected read-only the
# same way as blender-mcp above. Neither is launched or called by a recipe;
# detection is files only (installed extension manifests, server venvs), so
# `available` means "installed and wired", never "a Blender is connected
# right now" — only a tool call into a running Blender proves that.
BLENDER_LAB_MCP_ADDON_RELEASE = "1.0.3"
DCC_MCP_BLENDER_RELEASE = "0.2.35"
_EXTENSION_ID_RE = re.compile(r'^id\s*=\s*"([^"]+)"', re.M)
_EXTENSION_VERSION_RE = re.compile(r'^version\s*=\s*"([^"]+)"', re.M)


def _extension_manifest(subdir: str, ext_id: str):
    """(path, version) of an installed Blender extension, or (None, None).

    Parsed read-only from its blender_manifest.toml; nothing is imported.
    """
    for folder in _blender_mcp_addon_dirs():
        manifest = folder / subdir / "blender_manifest.toml"
        if not manifest.is_file():
            continue
        try:
            text = manifest.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        id_match = _EXTENSION_ID_RE.search(text)
        if id_match and id_match.group(1) == ext_id:
            version_match = _EXTENSION_VERSION_RE.search(text)
            return manifest, version_match.group(1) if version_match else None
    return None, None


def _repo_tools_dir() -> Path:
    return Path(__file__).resolve().parents[2] / ".tools"


def _blender_lab_server_exe():
    """The Lab MCP server executable, or None.

    BLENDER_LAB_MCP_SERVER wins as a decision (a wrong path is unavailable,
    never bypassed). Otherwise the checkout venv under .tools. Deliberately
    no PATH lookup: mcp-for-blender's uv tool also installs a `blender-mcp`
    command, and reporting that as the Lab server would be wrong.
    """
    env = os.environ.get("BLENDER_LAB_MCP_SERVER")
    if env:
        candidate = Path(env).expanduser()
        return candidate if candidate.is_file() else None
    venv = _repo_tools_dir() / "blender-lab-mcp" / "venv"
    for candidate in (venv / "Scripts" / "blender-mcp.exe", venv / "bin" / "blender-mcp"):
        if candidate.is_file():
            return candidate
    return None


def _detect_blender_lab_mcp(ctx: _Context) -> list[dict]:
    addon_path, addon_version = _extension_manifest("mcp", "mcp")
    server = _blender_lab_server_exe()
    mcpb_name = f"blender-{BLENDER_LAB_MCP_ADDON_RELEASE}.mcpb"
    mcpb = _repo_tools_dir() / "blender-lab-mcp" / mcpb_name
    reasons = []
    if addon_path is None:
        reasons.append(
            f"the Blender Lab MCP addon is not installed; download mcp-{BLENDER_LAB_MCP_ADDON_RELEASE}.zip "
            "from https://www.blender.org/lab/mcp-server/ (a copy is kept under .tools/blender-lab-mcp on the "
            "install machine), then Preferences > Extensions > Install from Disk and enable MCP")
    if server is None:
        reasons.append(
            "the Lab MCP server executable was not found; create its venv per docs/PROVIDERS.md "
            "or set BLENDER_LAB_MCP_SERVER to its blender-mcp executable")
    return [{
        "id": "blender-lab-mcp",
        "title": "Blender Lab MCP (official Blender Foundation Lab server, live editor + docs search)",
        "kind": "mcp-stdio",
        "available": addon_path is not None and server is not None,
        "version": addon_version,
        "path": str(server) if server else None,
        "reason": "; ".join(reasons),
        "capabilities": ["blender.lab_mcp.live_scene", "blender.lab_mcp.docs_search"],
        "details": {
            "command": [str(server)] if server else None,
            "env": {"BLENDER_MCP_PORT": "9876"},
            "license": "GPL-3.0-or-later",
            "upstream": "https://www.blender.org/lab/mcp-server/",
            "source": "https://projects.blender.org/lab/blender_mcp",
            "addon_path": str(addon_path) if addon_path else None,
            "addon_version": addon_version,
            "mcpb_bundle": str(mcpb) if mcpb.is_file() else None,
        },
        "use": "optional official live-Blender MCP for an agent chat: code execution and scene summaries in a "
               "running Blender, plus full-text search over the bundled Blender Python API reference and user "
               "manual (search_api_docs / search_manual_docs) — the documentation grounding no other Blender "
               "MCP ships. The addon socket defaults to localhost:9876, the same port as blender-mcp, so only "
               "one of the two addons can serve at a time (or set the Lab addon port and BLENDER_MCP_PORT to "
               "match). AssetForge never calls it; recipes stay headless.",
    }]


def _dcc_mcp_headless():
    """(venv root, bootstrap path, version) for the headless route, or Nones.

    DCC_MCP_BLENDER_VENV wins as a decision. The bootstrap runs inside
    Blender's own interpreter (--background --python .../blender_bootstrap.py)
    with the venv's site-packages on PYTHONPATH.
    """
    env = os.environ.get("DCC_MCP_BLENDER_VENV")
    roots = [Path(env).expanduser()] if env else [_repo_tools_dir() / "dcc-mcp-venv"]
    for root in roots:
        sites = [root / "Lib" / "site-packages"]
        lib = root / "lib"
        if lib.is_dir():
            sites.extend(sorted(p for p in lib.glob("python*/site-packages") if p.is_dir()))
        for site in sites:
            bootstrap = site / "dcc_mcp_blender" / "blender_bootstrap.py"
            if not bootstrap.is_file():
                continue
            version = None
            try:
                text = (site / "dcc_mcp_blender" / "__version__.py").read_text(
                    encoding="utf-8", errors="ignore")
                match = re.search(r'__version__\s*=\s*"([^"]+)"', text)
                version = match.group(1) if match else None
            except OSError:
                pass
            return root, bootstrap, version
    return None, None, None


def _detect_dcc_mcp_blender(ctx: _Context) -> list[dict]:
    addon_path, addon_version = _extension_manifest("dcc_mcp_blender", "dcc_mcp_blender")
    venv, bootstrap, venv_version = _dcc_mcp_headless()
    available = addon_path is not None or bootstrap is not None
    reason = ""
    if not available:
        reason = (
            f"DCC-MCP Blender is not installed; download "
            f"dcc_mcp_blender_addon_win64_v{DCC_MCP_BLENDER_RELEASE}.zip from the GitHub release "
            "(a copy is kept under .tools/dcc-mcp-blender on the install machine), then Preferences > "
            "Extensions > Install from Disk and enable DCC Buddy for Blender — or create the headless venv "
            "per docs/PROVIDERS.md and set DCC_MCP_BLENDER_VENV")
    return [{
        "id": "dcc-mcp-blender",
        "title": "DCC-MCP Blender (typed tools + bundled skills, live editor)",
        "kind": "mcp-http",
        "available": available,
        "version": addon_version or venv_version,
        "path": str(addon_path) if addon_path else (str(bootstrap) if bootstrap else None),
        "reason": reason,
        "capabilities": ["blender.dcc_mcp.typed_tools"],
        "details": {
            "gateway_url": "http://127.0.0.1:9765/mcp",
            "health_url": "http://127.0.0.1:9765/health",
            "license": "MIT (source); the assembled extension archive is GPL-3.0-or-later with the MIT notice retained",
            "upstream": "https://github.com/dcc-mcp/dcc-mcp-blender",
            "extension_path": str(addon_path) if addon_path else None,
            "extension_version": addon_version,
            "headless_venv": str(venv) if venv else None,
            "headless_bootstrap": str(bootstrap) if bootstrap else None,
            "headless_version": venv_version,
        },
        "use": "optional typed-tools live-Blender MCP for an agent chat: 52 bundled Blender skills behind "
               "progressive loading (32 meta tools first; through the gateway the surface is search / "
               "describe / load_skill / call with <dcc>.<instance>.<tool> slugs). Opening Blender starts "
               "the extension server and gateway on 127.0.0.1:9765; headless, run the bootstrap in details "
               "inside Blender --background. AssetForge never calls it; recipes stay headless.",
    }]


def _vrm_addon_info(init_path: Path):
    """(version) if `init_path` is the VRM addon's __init__.py, else None.

    Read-only text parse: the bl_info name must mention VRM (or the file
    must live in an io_scene_vrm package), and the version tuple or the
    sibling blender_manifest.toml supplies the version. Nothing is imported.
    """
    try:
        text = init_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    at = text.find("bl_info = {")
    block = text[at:at + 2500] if at >= 0 else text[:2500]
    named = re.search(r"""["']name["']\s*:\s*["'][^"']*VRM[^"']*["']""", block, re.I)
    if named is None and init_path.parent.name != "io_scene_vrm" and "io_scene_vrm" not in text[:2000]:
        return None
    manifest = init_path.parent / "blender_manifest.toml"
    if manifest.is_file():
        try:
            match = re.search(r'(?m)^version\s*=\s*"([^"]+)"',
                              manifest.read_text(encoding="utf-8", errors="ignore"))
            if match:
                return match.group(1)
        except OSError:
            pass
    if at >= 0:
        match = _BMCP_VERSION_RE.search(text, at)
        if match:
            major, minor = int(match.group(1)), int(match.group(2))
            patch = int(match.group(3) or 0)
            return f"{major}.{minor}.{patch}" if patch else f"{major}.{minor}"
    return "unknown"


def _detect_blender_vrm(ctx: _Context) -> list[dict]:
    """The saturday06 VRM Add-on for Blender (io_scene_vrm), detected only.

    BLENDER_VRM_ADDON_DIR wins as a decision (the addon folder itself or a
    folder containing io_scene_vrm). Without it, Blender's per-version
    addon and extension folders are scanned newest first. AssetForge never
    installs or enables it; mesh-lattice/mesh-jiggle work on imported
    characters either way, and anchor=bones reads VRM humanoid bone names.
    """
    explicit = _env_path("BLENDER_VRM_ADDON_DIR")
    folders = [explicit] if explicit is not None else _blender_mcp_addon_dirs()
    found_path, found_version = None, None
    for folder in folders:
        if not folder.is_dir():
            continue
        candidates = [folder / "io_scene_vrm" / "__init__.py", folder / "io_scene_vrm.py",
                      folder / "__init__.py"]
        # A Blender extension installs as a package folder named by its manifest id
        # (the VRM add-on's is "vrm"), one level under extensions/user_default.
        try:
            children = sorted(item for item in folder.iterdir() if item.is_dir())
        except OSError:
            children = []
        candidates.extend(child / "__init__.py" for child in children
                          if child.name == "io_scene_vrm" or (child / "blender_manifest.toml").is_file())
        if folder.name == "io_scene_vrm":
            candidates.insert(0, folder / "__init__.py")
        for candidate in candidates:
            if candidate.is_file():
                version = _vrm_addon_info(candidate)
                if version is not None:
                    found_path, found_version = candidate, version
                    break
        if found_path is not None:
            break
    reason = ""
    if found_path is None:
        if explicit is not None:
            reason = (f"BLENDER_VRM_ADDON_DIR points at {explicit}: no io_scene_vrm addon found there")
        else:
            reason = ("the VRM Add-on for Blender (io_scene_vrm, by saturday06) is not installed in any "
                      "Blender addon folder; install it from the Blender extensions store or "
                      "https://github.com/saturday06/VRM-Addon-for-Blender, enable it, or set "
                      "BLENDER_VRM_ADDON_DIR to its folder")
    return [{
        "id": "blender-vrm-addon",
        "title": "VRM Add-on for Blender (saturday06 io_scene_vrm, .vrm import/export)",
        "kind": "blender-addon",
        "available": found_path is not None,
        "version": found_version,
        "path": str(found_path) if found_path else None,
        "reason": reason,
        "capabilities": ["blender.vrm.import_export"],
        "details": {
            "addon_path": str(found_path) if found_path else None,
            "addon_version": found_version,
            "env": "BLENDER_VRM_ADDON_DIR",
            "upstream": "https://github.com/saturday06/VRM-Addon-for-Blender",
        },
        "use": "imports .vrm characters (VRoid Studio and friends) into Blender with VRM humanoid bones "
               "and spring bones. AssetForge detection is read-only; headless recipes only use it when "
               "the Blender that runs them has it enabled, and mesh-lattice anchor=bones recognises "
               "VRM bone names (hips/spine/chest/upperLeg) with or without it.",
    }]


CHARBABY_UPSTREAM = "https://github.com/directed-games/charbaby"
# Tested revision of CharBaby 0.1.0 (2026-12-20). Upstream is under active
# development; move this pin only after rerunning the contract and visual checks.
CHARBABY_PIN = "cc93f6225e5e929a9e40f76e92c49c9fb28e04a9"


def _detect_charbaby(ctx: _Context) -> list[dict]:
    """Check the source and isolated runtime without importing PyTorch or touching the GPU."""
    import tomllib

    root = (_env_path("CHARBABY_ROOT") or _repo_tools_dir() / "charbaby").resolve()
    python = root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    missing = [name for name in ("src/charbaby/pipeline.py", "blender/build_base_hd.py", "pyproject.toml")
               if not (root / name).is_file()]
    if not python.is_file():
        missing.append(str(python.relative_to(root)))
    version = None
    if not missing:
        try:
            version = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
        except (OSError, ValueError, KeyError, TypeError):
            missing.append("valid pyproject.toml version")
    revision = blenderskills.revision(root) if root.is_dir() else None
    return [{
        "id": "charbaby", "title": "CharBaby (rigged characters)", "kind": "owner",
        "available": not missing, "version": version, "path": str(root) if not missing else None,
        "reason": (f"missing {', '.join(missing)} in {root}; set CHARBABY_ROOT to a checkout with its .venv"
                   if missing else ""),
        "capabilities": ["character.generate"],
        "details": {"python": str(python), "upstream": CHARBABY_UPSTREAM, "pinned_commit": CHARBABY_PIN,
                    "revision": revision, "pin_matches": revision == CHARBABY_PIN},
        "use": "WIP optional route: reference photos to a rigged character with MPFB and Blender",
    }]


def _detect_comfy(ctx: _Context) -> list[dict]:
    project, home, local = ctx.project, ctx.home, ctx.local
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
        except (OSError, ValueError, TypeError):
            presets = 0
    state = _comfy_state() if comfy else {}
    music = bool(comfy and (comfy / "TOOLS" / "music.py").is_file())
    model3d = bool(comfy and (comfy / "TOOLS" / "model3d.py").is_file())
    return [{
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
        "details": {"presets": presets, "music": music, "model3d": model3d,
                    "workflow": bool(comfy and (comfy / "TOOLS" / "workflow.py").is_file()), "swarmui": state.get("swarm_root") or state.get("swarmRoot")},
        "use": "comfy-generate, texture-generate and sprite-generate render through its SwarmUI (started for the job when it is down); "
               "audio-music renders songs and comfy-3d builds a model from a picture through its ComfyUI"
               + ("" if music or not comfy else " (this comfy-forge has no TOOLS/music.py; update it to 0.8.0 or later)")
               + ("" if model3d or not comfy else " (this comfy-forge has no TOOLS/model3d.py; comfy-3d needs 0.11.0 or later)"),
    }]


def _detect_img2threejs(ctx: _Context) -> list[dict]:
    project = ctx.project
    img2_homes = _img2threejs_homes(ctx.home)
    img2 = find_owner("img2threejs", project, defaults=_newest_first(img2_homes, "img2threejs"), env="IMG2THREEJS_ROOT")
    img2_pointers = _skill_pointers(img2_homes, "img2threejs")
    return [{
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
    }]


# Godot's own `--version` line: major.minor[.patch].status[.build...], such as
# 4.7.2.stable.official.ed1daf0bf, 4.3.stable.mono.official or 4.4.dev3.custom_build.
# Another program's version number (Blender 5.3.0) does not have that shape.
GODOT_VERSION = r"(?m)^\s*(4\.\d+(?:\.\d+)?)\.(?:stable|dev|alpha|beta|rc)\d*\b"


def _detect_godot(ctx: _Context) -> list[dict]:
    from . import checkouts

    built = checkouts.installed("godot-mcp")
    godot_path, godot_version, failure = _probe_program(
        godot_candidates(ctx.project), ["--version"], GODOT_VERSION, "GODOT_EXE", "Godot 4")
    return [{
        "id": "godot",
        "title": "Godot 4 (headless)",
        "kind": "application",
        "available": godot_path is not None,
        "version": godot_version,
        "path": str(godot_path) if godot_path else None,
        "reason": "" if godot_path else (failure or (
            "Godot 4 was not found (looked at GODOT_EXE, GODOT, PATH, the winget package folder, "
            "the Godot install folders, Steam and the declared tool roots); set GODOT_EXE")),
        "capabilities": ["godot.import_check", "godot.headless", "godot.mcp"],
        "details": {"mcp": {"server": "godot-mcp", "built": str(built) if built else None,
                            "env": "GODOT_PATH", "env_set": bool(os.environ.get("GODOT_PATH"))}},
        "mcp": "godot-mcp: `assetforge engines --engine godot --print-config` prints it for every agent host"
               + ("" if built else "; `assetforge tool-setup godot-mcp` first builds the safe version"),
        "use": "engine-check: import a GLB into a throwaway Godot project and load it; live control is godot-mcp",
    }]


def _detect_unreal(ctx: _Context) -> list[dict]:
    explicit = _env_path("UNREAL_ENGINE_ROOT")
    roots = unreal_candidates(ctx.project)
    failure = ""
    if explicit is not None:
        root = _unreal_root(explicit)
        if root is None:
            failure = f"UNREAL_ENGINE_ROOT points at {explicit}: no Engine/Build/Build.version under it"
            roots = []
        else:
            roots = [root]
    best = None
    for root in roots:
        version, reason, details = _unreal_details(root)
        if version is None:
            failure = failure or f"{root}: {reason}"
            continue
        key = _version_key(version)
        if best is None or key > best[0]:
            best = (key, root, version, details)
    root, version, details = (best[1], best[2], best[3]) if best else (None, None, {})
    available = best is not None
    return [{
        "id": "unreal",
        "title": "Unreal Engine 5 (headless, built-in Unreal MCP)",
        "kind": "application",
        "available": available,
        "version": version,
        "path": str(root) if root else None,
        "reason": "" if available else (failure or UNREAL_SEARCHED),
        "capabilities": ["unreal.import_check", "unreal.headless", "unreal.mcp"],
        "details": details,
        "mcp": details.get("mcp", {}).get("endpoint") if details else None,
        "use": "engine-check --engine unreal: import a GLB into a throwaway Unreal project with UnrealEditor-Cmd and load "
               "what it saved in a second process; live editor control is the built-in Unreal MCP (http://127.0.0.1:8000/mcp, starts "
               "with the editor; the Unreal Assistant panel runs Claude Code, Codex, Cursor, OpenCode or a custom ACP agent)",
    }]


def _detect_unity(ctx: _Context) -> list[dict]:
    explicit = _env_path("UNITY_EXE")
    candidates = unity_candidates(ctx.project)
    failure = ""
    if explicit is not None:
        if not explicit.is_file():
            failure = f"UNITY_EXE points at {explicit}: no such file"
            candidates = []
        else:
            candidates = [explicit]
    unity_exe, unity_version = None, None
    for candidate in candidates:
        if not candidate.is_file():
            continue
        version = _unity_version(candidate)
        if version:
            unity_exe, unity_version = candidate, version
            break
        failure = failure or f"Unity was found at {candidate} but its release is not in the path (expected a folder like 6000.6.8f1)"
    details = {}
    if unity_exe:
        editor = unity_exe.parent
        server = config = None
        if ctx.project is not None:
            candidate = ctx.project.root / "Library" / "mcp-server" / "win-x64" / "gamedev-mcp-server.exe"
            server = str(candidate) if candidate.is_file() else None
            candidate = ctx.project.root / "UserSettings" / "AI-Game-Developer-Config.json"
            config = str(candidate) if candidate.is_file() else None
        details = {
            "root": str(editor),
            "mcp": {
                "cli": unity_cli(),
                "project_server": server,
                "project_config": config,
                "install": UNITY_MCP_INSTALL,
            },
        }
    available = unity_exe is not None
    return [{
        "id": "unity",
        "title": "Unity 6 (batch mode, Unity's own MCP)",
        "kind": "application",
        "available": available,
        "version": unity_version,
        "path": str(unity_exe) if unity_exe else None,
        "reason": "" if available else (failure or UNITY_SEARCHED),
        "capabilities": ["unity.import_check", "unity.export_target", "unity.headless", "unity.mcp"],
        "details": details,
        "mcp": "`unity mcp` (Unity CLI): `assetforge engines --engine unity --print-config` prints it for every agent host",
        "use": "engine-check --engine unity: import a GLB with glTFast into a throwaway Unity project and load it in a second "
               "batch-mode process (needs an active Unity licence); live editor control is `unity mcp`, with Unity-MCP as the alternative",
    }]


GIMP_SEARCHED = ("GIMP 3 was not found (looked at GIMP_EXE, PATH, %LOCALAPPDATA%\\Programs\\GIMP 3 "
                 "and %ProgramFiles%\\GIMP 3); install GIMP 3.2 or set GIMP_EXE")


def _detect_gimp(ctx: _Context) -> list[dict]:
    # GIMP 3 through the gimp-mcp plug-in. The plug-in runs inside GIMP and
    # listens on a local port; a closed GIMP is a start-it message, not a
    # missing install, so availability is the program plus the plug-in file.
    explicit = _env_path("GIMP_EXE")
    gimp_exe = None
    gimp_version = None
    gimp_reason = ""
    if explicit is not None:
        # A set variable is a decision: that file only, reported when wrong.
        if not explicit.is_file():
            gimp_reason = f"GIMP_EXE points at {explicit}: no such file"
        else:
            version = _gimp_version(explicit)
            if version and _gimp_supported(version):
                gimp_exe, gimp_version = explicit, version
            elif version:
                gimp_reason = f"GIMP_EXE points at {explicit}: GIMP {version}; gimp-mcp needs GIMP 3.2 or newer"
            else:
                gimp_reason = f"GIMP_EXE points at {explicit}: it did not report a GIMP version"
    else:
        gimp_candidates = _program_candidates(
            (), ("gimp-3.2.exe", "gimp-3.exe", "gimp.exe"),
            (r"%LOCALAPPDATA%\Programs\GIMP 3\bin\gimp-3.2.exe",
             r"%LOCALAPPDATA%\Programs\GIMP 3\bin\gimp-3.exe",
             r"%ProgramFiles%\GIMP 3\bin\gimp-3.2.exe",
             r"%ProgramFiles%\GIMP 3\bin\gimp-3.exe",
             r"%ProgramFiles%\GIMP 3\GIMP 3\bin\gimp-3.2.exe"),
        )
        for candidate in gimp_candidates:
            if not candidate.is_file():
                continue
            version = _gimp_version(candidate)
            if version and _gimp_supported(version):
                gimp_exe, gimp_version = candidate, version
                break
            if version:
                gimp_reason = f"GIMP {version} was found at {candidate}; gimp-mcp needs GIMP 3.2 or newer"
            elif not gimp_reason:
                gimp_reason = f"GIMP was found at {candidate} but did not report its version"
    gimp_folder = gimp.config_dir()
    gimp_plugin = gimp.plugin_installed(gimp_folder)
    gimp_port = gimp.configured_port(gimp_folder)
    # A listening localhost port answers in milliseconds; a closed one would
    # cost Windows two seconds of retries to refuse, so the probe is short.
    gimp_live = gimp.server_running(gimp_port, timeout=0.1) if (gimp_exe and gimp_plugin) else False
    if not gimp_exe:
        gimp_reason = gimp_reason or GIMP_SEARCHED
    elif not gimp_plugin:
        where = str(gimp_folder) if gimp_folder else "GIMP's per-user config folder"
        gimp_reason = (f"the gimp-mcp plug-in is not installed in {where}; run "
                       "`uvx gimp-mcp-plugin@latest install-plugin` and restart GIMP")
    return [{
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
    }]


def _detect_ffmpeg(ctx: _Context) -> list[dict]:
    ffmpeg_path, ffmpeg_version, failure = _probe_program(
        _program_candidates(("FFMPEG",), ("ffmpeg",),
                            (r"%LOCALAPPDATA%\Microsoft\WinGet\Links\ffmpeg.exe",
                             r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg*\*\bin\ffmpeg.exe",
                             r"%ProgramFiles%\ffmpeg\bin\ffmpeg.exe")),
        ["-version"], r"ffmpeg version (\S+)", "FFMPEG_EXE", "FFmpeg")
    return [{
        "id": "ffmpeg",
        "title": "FFmpeg",
        "kind": "cli",
        "available": ffmpeg_path is not None,
        "version": ffmpeg_version,
        "path": str(ffmpeg_path) if ffmpeg_path else None,
        "reason": "" if ffmpeg_path else (failure or "ffmpeg is not on PATH; set FFMPEG_EXE or install it"),
        "capabilities": ["media.convert", "media.frames_to_video", "audio.convert"],
        "use": "audio-* recipes trim, level and encode through it and measure loudness and true peak; teardown-film encodes its video through it; an agent also uses it for preview video from rendered frames",
    }]


def _detect_imagemagick(ctx: _Context) -> list[dict]:
    magick_path, magick_version, failure = _probe_program(
        _program_candidates(("MAGICK",), ("magick",),
                            (r"%ProgramFiles%\ImageMagick-*\magick.exe",)),
        ["-version"], r"ImageMagick (\d+\.\d+\.\d+(?:-\d+)?)", "MAGICK_EXE", "ImageMagick")
    return [{
        "id": "imagemagick",
        "title": "ImageMagick",
        "kind": "cli",
        "available": magick_path is not None,
        "version": magick_version,
        "path": str(magick_path) if magick_path else None,
        "reason": "" if magick_path else (failure or "magick is not on PATH; set MAGICK_EXE or install it"),
        "capabilities": ["image.convert.formats", "image.montage", "image.dds"],
        "use": "image-prep format=dds writes DXT1/DXT5 textures with mipmaps through it; an agent also uses it for EXR, contact sheets (`magick montage`) and one-line conversions",
    }]


def _detect_gltfpack(ctx: _Context) -> list[dict]:
    from . import pins  # stdlib only

    pinned = pins.installed("gltfpack")
    path, version, failure = _probe_program(
        _program_candidates(("GLTFPACK_EXE",), ("gltfpack",), (), (pinned,) if pinned else ()),
        ["-v"], r"gltfpack (\d+\.\d+(?:\.\d+)?)", "GLTFPACK_EXE", "gltfpack")
    return [{
        "id": "gltfpack",
        "title": "gltfpack (meshoptimizer)",
        "kind": "cli",
        "available": path is not None,
        "version": version,
        "path": str(path) if path else None,
        "reason": "" if path else ((failure + "; fix it, or unset it and run `assetforge tool-setup gltfpack`") if failure else
                                   "gltfpack is not installed: run `assetforge tool-setup gltfpack` (pinned 1.3, SHA-256 checked) "
                                   "or set GLTFPACK_EXE"),
        "capabilities": ["glb.web"],
        "use": "glb-web packs a GLB for browsers: meshopt geometry compression, quantization, KTX2 (BasisU) or WebP textures",
    }]


def _detect_eyeproof(ctx: _Context) -> list[dict]:
    """`eyeproof model`, the detector behind MESH-SIDES. A version number is not enough: 1.0.0 answers
    `--version` and has no `model` command, so the command itself is asked for."""
    from . import sides  # imports this module

    path = version = None
    command, failure = [], ""
    explicit = _env_path("EYEPROOF_EXE")
    for candidate in [explicit] if explicit else _program_candidates((), ("eyeproof",), ()):
        if not candidate.is_file():
            failure = f"EYEPROOF_EXE points at {candidate}: no such file" if explicit else failure
            continue
        start = sides.starter(candidate)
        said = run([*start, "--version"], timeout=25, isolate_python=True)
        found = re.search(r"eyeproof (\d+\.\d+(?:\.\d+)?)", f"{said.get('stdout', '')}\n{said.get('stderr', '')}")
        if not found:
            failure = failure or f"{candidate} did not report an eyeproof version: {_said(said, said.get('stdout', ''))}"
            continue
        if run([*start, "model", "--help"], timeout=25, isolate_python=True).get("returncode") != 0:
            failure = failure or f"eyeproof {found.group(1)} has no `model` command; 1.1.0 of the Ultimate AI Starter Bundle has it"
            continue
        path, version, command = candidate, found.group(1), start
        break
    return [{
        "id": "eyeproof",
        "title": "eyeproof (every side of a model, measured)",
        "kind": "cli",
        "available": path is not None,
        "version": version,
        "path": str(path) if path else None,
        "reason": "" if path else (failure or "eyeproof is not on PATH: it comes with the Ultimate AI Starter Bundle "
                                   "(visual-verification skill, 1.1.0 or later), or set EYEPROOF_EXE to it"),
        "capabilities": ["mesh.sides"],
        "use": "MESH-SIDES: finds a picture projected through a model, smeared or missing sides, holes and clipping parts",
        "details": {"command": command},
    }]


def terrain3d_addon(folder: Path) -> tuple[Path | None, str | None, str]:
    """(addons/terrain_3d folder, version, failure) for a folder that is the addon itself, holds
    `addons/terrain_3d`, or is an install root. Reads plugin.cfg only; never loads the addon."""
    for candidate in (folder, folder / "addons" / "terrain_3d", folder / "terrain_3d"):
        cfg = candidate / "plugin.cfg"
        if cfg.is_file():
            try:
                text = cfg.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                return None, None, f"{cfg} is unreadable: {exc}"
            if 'name="Terrain3D"' not in text:
                return None, None, f"{cfg} is not Terrain3D's plugin.cfg"
            match = re.search(r'^version="([^"]+)"', text, re.M)
            if not (candidate / "terrain.gdextension").is_file():
                return None, None, f"{candidate} has no terrain.gdextension (an incomplete copy)"
            return candidate, match.group(1) if match else None, ""
    return None, None, f"{folder} holds no addons/terrain_3d/plugin.cfg"


def _detect_terrain3d(ctx: _Context) -> list[dict]:
    from . import pins  # stdlib only

    chosen = _env_path("TERRAIN3D_ADDON")
    if chosen is not None:
        addon, version, failure = terrain3d_addon(chosen)
        if failure:
            failure = f"TERRAIN3D_ADDON: {failure}"
    else:
        marker = pins.installed("terrain3d")
        addon, version, failure = terrain3d_addon(marker.parent) if marker else (None, None, "")
    return [{
        "id": "terrain3d",
        "title": "Terrain3D (Godot 4 terrain addon)",
        "kind": "addon",
        "available": addon is not None,
        "version": version,
        "path": str(addon) if addon else None,
        "reason": "" if addon else ((failure + "; fix it, or unset it and run `assetforge tool-setup terrain3d`") if failure else
                                    "Terrain3D is not installed: run `assetforge tool-setup terrain3d` (pinned 1.1.0, SHA-256 "
                                    "checked) or set TERRAIN3D_ADDON to an addons/terrain_3d folder"),
        "capabilities": ["terrain.generate (target godot)"],
        "use": "terrain-generate --set target=godot writes Terrain3D region files and a scene, reloaded in Godot as proof",
    }]


def _detect_material_maker(ctx: _Context) -> list[dict]:
    from . import matmaker  # stdlib only; never starts Material Maker (it opens a window)

    return [matmaker.state()]


def _detect_teardown(ctx: _Context) -> list[dict]:
    return [_teardown(ctx.project, ctx.home, ctx.node)]


AUDIO_USES = {
    "speech": "audio-voice: Qwen3-TTS designs a voice from a description and clones it for every line; Dia speaks nonverbals like (laughs) (gasps); Whisper checks each take's words",
    "sfx": "audio-sfx: MOSS-SoundEffect v2 makes a sound from a text prompt; CLAP ranks each take against kinds of sound and the prompt",
    "kokoro": "audio-voice engine=kokoro: fast preset voices, CPU-capable",
}


def _audio_ids() -> tuple[str, ...]:
    from . import audio  # audio imports util only; kept local to keep detect() import-light

    return tuple(f"audio-{name}" for name in audio.RUNTIMES)


def _detect_audio(ctx: _Context) -> list[dict]:
    from . import audio

    found = []
    for name in audio.RUNTIMES:
        state = audio.runtime_state(name)
        state["use"] = AUDIO_USES.get(name, "")
        found.append(state)
    return found


def _detect_kimodo(ctx: _Context) -> list[dict]:
    from . import motion

    state = motion.runtime_state()
    state["use"] = "motion-generate: Kimodo-SOMA makes human motion from a text prompt (NPZ + SOMA-77 BVH to retarget in Blender)"
    return [state]


def _detect_acestep(ctx: _Context) -> list[dict]:
    from . import acestep

    return [acestep.runtime_state()]


def _detect_motionbricks(ctx: _Context) -> list[dict]:
    from . import motionbricks

    return [motionbricks.runtime_state()]


# Every provider, in the order `detect()` reports them. Each detector returns
# its own entries and runs nothing another one needs, so `get(id)` runs only
# its own and the full sweep runs them all at once.
DETECTORS = (
    (("pillow",), _detect_pillow),
    (("node",), _detect_node),
    (("gltf-transform",), _detect_gltf_transform),
    (("gltf-validator",), _detect_gltf_validator),
    (("blender",), _detect_blender),
    (("blender-skills",), _detect_blender_skills),
    (("blender-mcp",), _detect_blender_mcp),
    (("blender-lab-mcp",), _detect_blender_lab_mcp),
    (("dcc-mcp-blender",), _detect_dcc_mcp_blender),
    (("blender-vrm-addon",), _detect_blender_vrm),
    (("charbaby",), _detect_charbaby),
    (("comfy-forge",), _detect_comfy),
    (("img2threejs",), _detect_img2threejs),
    (("godot",), _detect_godot),
    (("unreal",), _detect_unreal),
    (("unity",), _detect_unity),
    (("gimp",), _detect_gimp),
    (("ffmpeg",), _detect_ffmpeg),
    (("imagemagick",), _detect_imagemagick),
    (("material-maker",), _detect_material_maker),
    (("gltfpack",), _detect_gltfpack),
    (("eyeproof",), _detect_eyeproof),
    (("terrain3d",), _detect_terrain3d),
    (("teardown",), _detect_teardown),
    (_audio_ids, _detect_audio),
    (("kimodo",), _detect_kimodo),
    (("motionbricks",), _detect_motionbricks),
    (("ace-step",), _detect_acestep),
)


def _ids(entry) -> tuple[str, ...]:
    ids = entry[0]
    return ids() if callable(ids) else ids


def _run_detector(index: int, ctx: _Context) -> list[dict]:
    """One detector's entries. A detector that raises (a damaged VERSION file,
    an unreadable folder) makes its providers unavailable with the error as
    the reason; it never takes detection of the others down with it."""
    entry = DETECTORS[index]
    try:
        return entry[1](ctx)
    except Exception as exc:  # noqa: BLE001 - reported per provider, never fatal
        try:
            ids = _ids(entry)
        except Exception:  # noqa: BLE001
            ids = (entry[1].__name__.replace("_detect_", ""),)
        return [{
            "id": provider_id,
            "title": provider_id,
            "kind": "unknown",
            "available": False,
            "version": None,
            "path": None,
            "reason": f"detection failed: {type(exc).__name__}: {exc}",
            "capabilities": [],
        } for provider_id in ids]


def _detect(project=None) -> list[dict]:
    """Every provider, detectors running concurrently (most of the time is
    spent waiting for `--version` probes). Output order is the table order.
    Inside a snapshot, providers that `get()` already detected are reused."""
    from concurrent.futures import ThreadPoolExecutor

    entry = _cache_entry(project)
    known = dict(entry["parts"]) if entry is not None else {}
    ctx = _Context(project)
    pending = [index for index in range(len(DETECTORS)) if index not in known]
    with _owner_walks(),          ThreadPoolExecutor(max_workers=max(1, len(pending)), thread_name_prefix="assetforge-detect") as pool:
        futures = {index: pool.submit(_run_detector, index, ctx) for index in pending}
        results = {index: future.result() for index, future in futures.items()}
    if entry is not None:
        entry["parts"].update(results)
    results.update(known)
    providers = []
    for index in range(len(DETECTORS)):
        providers.extend(copy.deepcopy(results[index]))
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


ALIASES = {"comfy-kit": "comfy-forge", "blender_mcp": "blender-mcp", "mcp-for-blender": "blender-mcp", "blender-lab": "blender-lab-mcp", "dcc-mcp": "dcc-mcp-blender",
           "ue": "unreal", "unreal-engine": "unreal", "unity-editor": "unity"}


def _detector_index(provider_id: str) -> int | None:
    for index, entry in enumerate(DETECTORS):
        if provider_id in _ids(entry):
            return index
    return None


def get(provider_id: str, project=None) -> dict:
    """One provider. Outside a snapshot only its own detector runs; inside one
    the snapshot's facts are used (detected once, then shared)."""
    provider_id = ALIASES.get(provider_id, provider_id)
    entry = _cache_entry(project)
    if entry is not None and entry["full"] is not None:
        items = copy.deepcopy(entry["full"])
    else:
        index = _detector_index(provider_id)
        if index is None:
            items = []
        elif entry is None:
            items = _run_detector(index, _Context(project))
        else:
            if index not in entry["parts"]:
                entry["parts"][index] = _run_detector(index, _Context(project))
            items = copy.deepcopy(entry["parts"][index])
    for item in items:
        if item["id"] == provider_id:
            return item
    return {"id": provider_id, "title": provider_id, "available": False, "reason": "unknown provider"}


def tool_versions(project=None) -> dict:
    versions = {"python": sys.version.split()[0], "platform": sys.platform}
    for item in detect(project):
        if item["available"] and item.get("version"):
            versions[item["id"]] = item["version"]
    return versions
