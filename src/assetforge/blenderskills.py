"""Read-only integration with EL4CTEO/blender-skills.

blender-skills is an optional owner: it provides the Blender workflows and
scripts, while AssetForge detects it, exposes its catalog to agents and
delegates controlled headless runs. Nothing here installs or updates upstream.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from .util import first_line, read_json, run

CORE = "blender-core"
QA = "blender-asset-qa"

# Route names map AssetForge work to the skill that owns it. The values are
# ordered: the first available skill is the primary recommendation. Names that
# only exist in 1.x checkouts (blender-texturing, blender-time-of-day,
# blender-workflow-recipes: folded into pbr-materials, weather-fx and
# pipeline-automation in 2.0) stay as later fallbacks, so both lines resolve.
ROUTES = {
    "core": ["blender-core"],
    "scene": ["blender-scene-setup"],
    "modeling": ["blender-hardsurface-modeling", "blender-geometry-nodes", "blender-environment-kits"],
    "sculpting": ["blender-sculpting"],
    "uv": ["blender-retopology-uv"],
    "texturing": ["blender-pbr-materials", "blender-texturing"],
    "materials": ["blender-pbr-materials", "blender-texturing"],
    "baking": ["blender-texture-baking"],
    "rigging": ["blender-character-rigging", "blender-facial-shapekeys"],
    "animation": ["blender-animation"],
    "optimization": ["blender-game-optimization"],
    "export": ["blender-export-pipelines"],
    "qa": ["blender-asset-qa"],
    "rendering": ["blender-rendering", "blender-lighting-lookdev", "blender-compositing"],
    "lighting": ["blender-lighting-lookdev", "blender-weather-fx", "blender-time-of-day"],
    "camera": ["blender-camera-framing"],
    "compositing": ["blender-compositing"],
    "splats": ["blender-gaussian-splats"],
    "simulation": ["blender-simulation"],
    "clothing": ["blender-clothing"],
    "hair": ["blender-hair-grooming"],
    "facial": ["blender-facial-shapekeys"],
    "npr": ["blender-stylized-npr"],
    "weather": ["blender-weather-fx", "blender-time-of-day"],
    "video": ["blender-video-editing"],
    "addon": ["blender-addon-development"],
    "pipeline": ["blender-pipeline-automation", "blender-workflow-recipes"],
    "recipes": ["blender-workflow-recipes", "blender-pipeline-automation"],
}


def _layout(path: Path) -> tuple[Path, Path] | None:
    """Accept either a checkout (skills/<name>) or an installed skills folder."""
    path = Path(path).resolve()
    for base in (path, path / "skills"):
        if (base / CORE / "SKILL.md").is_file() and (base / QA / "SKILL.md").is_file():
            return path, base
    return None


def locate(project=None) -> tuple[tuple[Path, Path] | None, str]:
    home = Path.home()
    explicit = os.environ.get("BLENDER_SKILLS_ROOT")
    if explicit:
        found = _layout(Path(explicit).expanduser())
        if found:
            return found, ""
        return None, f"BLENDER_SKILLS_ROOT does not contain {CORE}/SKILL.md: {explicit}"

    configured = None
    if project is not None:
        configured = (project.data.get("integrations") or {}).get("blender_skills")
        if configured:
            candidate = Path(str(configured)).expanduser()
            if not candidate.is_absolute():
                candidate = project.root / candidate
            candidate = candidate.resolve()
            found = _layout(candidate)
            if found:
                return found, ""
            return None, f"integrations.blender_skills does not contain {CORE}/SKILL.md: {configured}"

    candidates = (
        home / "blender-skills",
        home / ".claude" / "skills",
        home / ".agents" / "skills",
    )
    for candidate in candidates:
        found = _layout(candidate)
        if found:
            return found, ""
    # A clone beside other tools, found the same bounded way as comfy-kit.
    # Imported here because providers imports this module.
    from . import providers

    checkout = providers._breadth_first(providers._declared_roots(project), "blender-skills")
    if checkout is not None:
        found = _layout(checkout)
        if found:
            return found, ""
    return None, (
        "blender-skills was not found; clone https://github.com/EL4CTEO/blender-skills into a tool root, "
        "or set BLENDER_SKILLS_ROOT or integrations.blender_skills"
    )


def release_version(root: Path) -> str | None:
    """The upstream release number lives in the plugin manifest; per-skill
    metadata can lag a release (1.3.0 shipped with 1.2.0 skill metadata)."""
    try:
        value = read_json(root / ".claude-plugin" / "plugin.json").get("version")
    except (OSError, ValueError, AttributeError):
        return None
    return str(value) if value else None


def _frontmatter(path: Path) -> dict:
    """name, description, license and version from SKILL.md frontmatter.
    Tolerant: a UTF-16 or damaged file yields what can be read, never an error."""
    try:
        raw = path.read_bytes()
    except OSError:
        return {}
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16", errors="replace")
    else:
        text = raw.decode("utf-8-sig", errors="replace")
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    block = text[3:end] if end != -1 else text[3:]
    data = {}
    for key in ("name", "description", "license"):
        match = re.search(rf"^{key}:\s*(.+)$", block, re.M)
        if match:
            data[key] = match.group(1).strip().strip('"').strip("'")
    version = re.search(r"^\s+version:\s*[\"']?([^\"'\n]+)", block, re.M)
    if version:
        data["version"] = version.group(1).strip()
    return data


def catalog(skills_dir: Path) -> list[dict]:
    items = []
    for folder in sorted(skills_dir.iterdir()):
        markdown = folder / "SKILL.md"
        if not folder.is_dir() or not markdown.is_file():
            continue
        meta = _frontmatter(markdown)
        scripts = sorted((folder / "scripts").glob("*.py")) if (folder / "scripts").is_dir() else []
        items.append({
            "name": meta.get("name") or folder.name,
            "description": meta.get("description") or "",
            "version": meta.get("version"),
            "license": meta.get("license"),
            "path": str(folder),
            "skill_md": str(markdown),
            "scripts": [str(path) for path in scripts],
        })
    return items


def revision(root: Path) -> str | None:
    if not (root / ".git").exists():
        return None
    # GIT_DIR and friends (set inside a git hook) override -C and would
    # report another repository's HEAD.
    scrub = {name: None for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
                                     "GIT_OBJECT_DIRECTORY", "GIT_CEILING_DIRECTORIES")}
    result = run(["git", "-C", str(root), "rev-parse", "HEAD"], timeout=15, env=scrub)
    if result["returncode"] == 0:
        return first_line(result["stdout"])
    return None


def route(name: str, skills: list[dict]) -> list[dict]:
    names = ROUTES.get(name, [])
    by_name = {item["name"]: item for item in skills}
    return [by_name[item] for item in names if item in by_name]


def describe(project=None) -> dict:
    found, reason = locate(project)
    if found is None:
        return {
            "id": "blender-skills",
            "title": "blender-skills agent workflows",
            "kind": "skill",
            "available": False,
            "version": None,
            "path": None,
            "reason": reason,
            "capabilities": [f"blender.skill.{name}" for name in ROUTES],
            "details": {"skills": 0, "routes": sorted(ROUTES)},
        }
    root, skills_dir = found
    skills = catalog(skills_dir)
    skill_version = next((item["version"] for item in skills if item["name"] == CORE), None)
    return {
        "id": "blender-skills",
        "title": "blender-skills agent workflows",
        "kind": "skill",
        "available": True,
        "version": release_version(root) or skill_version,
        "path": str(root),
        "reason": "",
        "capabilities": [f"blender.skill.{name}" for name in ROUTES],
        "details": {
            "skill_version": skill_version,
            "skills": len(skills),
            "skills_dir": str(skills_dir),
            "revision": revision(root),
            "license": "MIT",
            "routes": sorted(ROUTES),
            "catalog": [item["name"] for item in skills],
        },
    }
