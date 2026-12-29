"""Recipe loading and parameter validation.

Recipes are declarative JSON. They may only name step kinds implemented in
`runner.py`; a recipe file can never carry shell commands or code. The one step
that runs code (`blender.script`) takes the script as an input the caller names.
"""

from __future__ import annotations

import difflib
import re
from pathlib import Path

from .util import read_json, safe_name

STEP_NAMES = {
    "image.inspect",
    "image.convert",
    "image.thumbnail",
    "image.pack_orm",
    "image.atlas",
    "image.tileable",
    "image.pbr",
    "image.cutout",
    "image.finish",
    "gimp.cutout",
    "gimp.text",
    "image.pixelate",
    "image.slice",
    "material.export",
    "blender.collision",
    "godot.physics",
    "godot.navmesh",
    "glb.web",
    "terrain.generate",
    "glb.inspect",
    "glb.validate",
    "glb.optimize",
    "glb.compare",
    "blender.sample",
    "blender.gameready",
    "blender.convert",
    "blender.sprites",
    "blender.lattice",
    "image.lattice",
    "blender.jiggle",
    "blender.retarget",
    "blender.sdf_sculpt",
    "blender.print_qa",
    "blender.clay_sheet",
    "blender.flatten",
    "blender.script",
    "blender.skills.build",
    "blender.skills.material",
    "blender.skills.qa",
    "blender.skills.export",
    "blender.skills.run",
    "comfykit.detect",
    "comfykit.generate",
    "comfykit.edit",
    "comfykit.import",
    "img2threejs.probe",
    "img2threejs.codegen",
    "teardown.build",
    "teardown.capture",
    "audio.voice",
    "audio.sfx",
    "audio.source",
    "audio.finish",
    "acestep.edit",
    "comfyforge.music",
    "comfyforge.model3d",
    "comfyforge.workflow",
    "charbaby.generate",
    "charbaby.check",
    "motion.generate",
    "motion.inbetween",
    "asset.record",
}

TRUE_WORDS = ("1", "true", "yes", "on")
FALSE_WORDS = ("0", "false", "no", "off")

RECIPE_ID = re.compile(r"^[a-z][a-z0-9-]{1,48}$")


class RecipeError(ValueError):
    pass


def builtin_dir() -> Path:
    return Path(__file__).resolve().parent / "data" / "recipes"


def _validate(recipe: dict, source: str) -> dict:
    if not isinstance(recipe, dict) or recipe.get("schema") != 1:
        raise RecipeError(f"{source}: schema must be 1")
    rid = recipe.get("id")
    if not isinstance(rid, str) or not RECIPE_ID.match(rid):
        raise RecipeError(f"{source}: invalid id")
    if not recipe.get("title"):
        raise RecipeError(f"{source}: title is required")
    steps = recipe.get("steps")
    if not isinstance(steps, list) or not steps:
        raise RecipeError(f"{source}: steps must be a non-empty list")
    unknown = [step for step in steps if step not in STEP_NAMES]
    if unknown:
        raise RecipeError(f"{source}: unknown step(s): {', '.join(unknown)}")
    parameters = recipe.get("params") or {}
    if not isinstance(parameters, dict):
        raise RecipeError(f"{source}: params must be an object")
    for name, spec in parameters.items():
        if not isinstance(spec, dict) or spec.get("type") not in ("string", "integer", "boolean"):
            raise RecipeError(f"{source}: param {name!r} has unsupported type")
        if spec["type"] == "integer" and not isinstance(spec.get("default", 0), int):
            raise RecipeError(f"{source}: integer param {name!r} needs an integer default")
        choices = spec.get("choices")
        if choices is not None and not isinstance(choices, list):
            raise RecipeError(f"{source}: param {name!r} choices must be a list")
        aliases = spec.get("aliases")
        if aliases is not None and (not isinstance(aliases, dict)
                                    or any(not isinstance(v, str) or (choices and v not in choices)
                                           for v in aliases.values())):
            raise RecipeError(f"{source}: param {name!r} aliases must map names to its choices")
    recipe.setdefault("input", {})
    named = recipe.get("inputs") or {}
    if not isinstance(named, dict):
        raise RecipeError(f"{source}: inputs must be an object")
    for name, spec in named.items():
        if not isinstance(spec, dict) or spec.get("kind") not in ("image", "directory", "file", "mesh"):
            raise RecipeError(f"{source}: input {name!r} has unsupported kind")
    recipe.setdefault("params", {})
    return recipe


def _load_folder(folder: Path, recipes: dict, broken: list | None) -> None:
    """Load every recipe in one folder. With `broken` given, a file that does
    not load is recorded there and skipped instead of stopping the rest."""
    if not folder.exists():
        return
    for path in sorted(folder.glob("*.json")):
        try:
            recipe = _validate(read_json(path), str(path))
        except (OSError, ValueError) as exc:
            if broken is None:
                raise RecipeError(str(exc)) from exc
            broken.append({"file": str(path), "stem": path.stem, "error": str(exc)})
            continue
        recipes[recipe["id"]] = recipe


def load_all(project=None, broken: list | None = None) -> dict[str, dict]:
    """Built-in recipes, then the project's own (which override by id).

    A broken built-in recipe is a packaging defect and raises. A broken
    project recipe is skipped so it cannot block every other recipe; it is
    appended to `broken` when the caller passes a list, and `get` still
    raises when that very recipe is asked for."""
    recipes: dict[str, dict] = {}
    _load_folder(builtin_dir(), recipes, None)
    if project is not None:
        _load_folder(project.root / "recipes", recipes, broken if broken is not None else [])
    return dict(sorted(recipes.items()))


def problems(project=None) -> list[dict]:
    """Project recipe files that do not load: [{file, stem, error}]."""
    broken: list[dict] = []
    load_all(project, broken)
    return broken


def suggest(word: str, choices) -> str:
    """'; did you mean X?' for a near miss, else an empty string."""
    close = difflib.get_close_matches(str(word), [str(item) for item in choices], n=1, cutoff=0.6)
    return f"; did you mean {close[0]!r}?" if close else ""


def get(recipe_id: str, project=None) -> dict:
    broken: list[dict] = []
    recipes = load_all(project, broken)
    if recipe_id not in recipes:
        for item in broken:
            if item["stem"] == recipe_id:
                raise RecipeError(f"recipe {recipe_id!r} does not load ({item['file']}): {item['error']}")
        raise RecipeError(f"unknown recipe {recipe_id!r}" + (suggest(recipe_id, recipes)
                                                             or f"; available: {', '.join(recipes) or 'none'}"))
    return recipes[recipe_id]


# Decimal parameters travel as strings, so a recipe keeps exactly what was typed. These take a
# number and nothing else (loudness, seconds or duration also take a word).
NUMBERS = frozenset("""
agent_height agent_radius ao_strength blend break_high break_seconds bvh_scale cell_height cell_size closeup
decimate decimate_glb drop emission_cap exponent feature_scale height_blur height_m kind_floor mask_falloff
match_floor match_pass match_warn max_climb max_slope metallic min_connected min_coverage pitch roughness
roughness_variation simplify size_m slope_rock speed strength tempo_tolerance texture_quality tilt true_peak voxel yaw
""".split())


def parse_value(name: str, raw: str, spec: dict):
    kind = spec.get("type")
    if kind == "string" and name in NUMBERS and str(raw).strip():
        try:
            float(raw)
        except ValueError as exc:
            raise RecipeError(f"{name} must be a number, got {raw!r}") from exc
    if kind == "integer":
        try:
            value = int(raw)
        except ValueError as exc:
            raise RecipeError(f"{name} must be an integer, got {raw!r}") from exc
    elif kind == "boolean":
        if isinstance(raw, bool):
            value = raw
        else:
            word = str(raw).strip().lower()
            if word in TRUE_WORDS:
                value = True
            elif word in FALSE_WORDS:
                value = False
            else:
                # A typo such as "ture" must not quietly become false.
                raise RecipeError(f"{name} must be true or false, got {raw!r}")
    else:
        value = raw
    aliases = spec.get("aliases")
    if aliases and isinstance(value, str):
        # Older spellings keep working without being advertised in `choices`.
        value = aliases.get(value.strip().lower(), value)
    choices = spec.get("choices")
    if choices and value not in choices:
        raise RecipeError(f"{name} must be one of {', '.join(map(str, choices))}")
    return value


def resolve_params(recipe: dict, overrides: dict[str, str] | None = None) -> dict:
    params = {name: spec.get("default") for name, spec in recipe.get("params", {}).items()}
    for name, raw in (overrides or {}).items():
        spec = recipe.get("params", {}).get(name)
        if spec is None:
            names = sorted(recipe.get("params", {}))
            raise RecipeError(f"recipe {recipe['id']} has no parameter {name!r}{suggest(name, names)}; "
                              f"its parameters: {', '.join(names) or 'none'}")
        params[name] = parse_value(name, raw, spec)
    for name, spec in recipe.get("params", {}).items():
        if spec.get("required") and params.get(name) in (None, ""):
            raise RecipeError(f"parameter {name!r} is required")
    return params


def asset_name(recipe: dict, inputs: dict[str, Path]) -> str:
    first = next(iter(inputs.values()), None)
    base = first.stem if first else recipe["id"]
    return safe_name(f"{base}-{recipe['id']}", fallback=recipe["id"])
