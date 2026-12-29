"""Job runner: maps recipe steps to real operations and records evidence.

The runner writes one job folder per non-dry run. A step failure stops the
pipeline, marks the job FAILED and leaves the asset folder for inspection.

The step handlers live in `assetforge.steps` (one module per domain); this
file keeps the dispatch tables, the pre-run checks and `execute()`. The
sibling modules are imported here as before, so `runner.<module>` (and tests
patching e.g. `assetforge.runner.comfybackend.swarm`) keep working.
"""

from __future__ import annotations

import os
import shutil

from pathlib import Path

from . import acestep, adapters, audio, comfybackend, gameready, gimp, gpuwatch, images, lattice, motion, motionbricks, official, providers, renderqa, sprites, texture  # noqa: F401
from .glb import GlbError
from .recipes import asset_name, RecipeError
from .steps.audio import _acestep_edit, _audio_finish, _audio_sfx, _audio_source, _audio_voice, _comfyforge_music
from .steps.base import (_asset_record, _gpu_tenants, _mark_failed, _num_param, _views_param, Context, IMAGE_SUFFIXES, MESH_SUFFIXES,
                         ProviderMissing, RunFailed, ValidationFailed)
from .steps.blender import (_blender_clay_sheet, _blender_convert, _blender_flatten, _blender_gameready, _blender_jiggle, _blender_lattice,
                            _blender_print_qa, _blender_retarget, _blender_sample, _blender_sdf_sculpt, _blender_sprites, _retarget_frames,
                            _retarget_scale, _sdf_sculpt_args, CLAY_VIEWS)
from .steps.blender_skills import (_blender_skills_build, _blender_skills_export, _blender_skills_material, _blender_skills_qa,
                                   _blender_skills_run)
from .steps.charbaby import check_character, generate_character
from .steps.comfy import (_comfyforge_model3d, _comfyforge_workflow, _comfykit_check, _comfykit_edit, _comfykit_generate,
                          _comfykit_import, workflow_params)
from .steps.glb import _glb_compare, _glb_inspect, _glb_optimize, _glb_validate
from .steps.image import (_gimp_cutout, _gimp_text, _image_atlas, _image_convert, _image_cutout, _image_finish, _image_inspect,
                          _image_lattice, _image_pack_orm, _image_pbr, _image_pixelate, _image_slice, _image_thumbnail, _image_tileable)
from .steps.motion import _motion_generate, _motion_inbetween
from .steps.material import _material_export
from .steps.navigation import _godot_navmesh
from .steps.webpack import _glb_web
from .steps.terrain import _terrain_generate
from .steps.physics import _blender_collision, _godot_physics
from .steps import script as script_step
from .steps.web import (_img2threejs_codegen, _img2threejs_probe, _teardown_build, _teardown_capture, _teardown_capture_args)
from .store import Job, Project, StoreError

# Every name the step modules define stays importable from here (tests, older callers).
from .steps.base import (  # noqa: F401
    _base,
    _contact_sheet,
    _gpu_render_turn,
    _param_float,
    _provider,
    _render_cwd,
    _unit_param,
    _worst,
    IMAGE_WORK,
    load_size,
    STEP_SUFFIXES,
)
from .steps.image import (  # noqa: F401
    _gimp_cutout_run,
    _gimp_text_run,
)
from .steps.glb import (  # noqa: F401
    _genus_param,
)
from .steps.blender import (  # noqa: F401
    SCULPT_VIEWS,
)
from .steps.blender_skills import (  # noqa: F401
    _blender_blend,
    _blender_qa_gate,
    _blender_skills,
    _blender_visual_review,
    _drop_save_backup,
    _qa_objects,
    _res_margin_args,
)
from .steps.comfy import (  # noqa: F401
    _edit_checks,
    _edit_mask,
    _edit_paste_and_measure,
    _rename_generated,
)
from .steps.web import (  # noqa: F401
    _teardown_copy_sim,
    _teardown_entry,
    ENTRY,
    SIZE,
    STILLS,
    TEARDOWN_MAX_BYTES,
    TEARDOWN_SKIP,
)
from .steps.audio import (  # noqa: F401
    _alternates,
    _asr_check,
    _audio_lines,
    _audio_runtime,
    _audio_work,
    _clap_check,
    _clap_scores,
    _record_takes,
    _repeats,
    _report_items,
    _take_rank,
    _worker_timeout,
    _worker_warnings,
    CLAP_PASS,
    CLAP_WARN,
    MUSIC_KEY,
    SECONDS_PER_TAKE,
)


HANDLERS = {
    "image.inspect": _image_inspect,
    "image.convert": _image_convert,
    "image.thumbnail": _image_thumbnail,
    "image.pack_orm": _image_pack_orm,
    "image.atlas": _image_atlas,
    "image.tileable": _image_tileable,
    "image.pbr": _image_pbr,
    "image.cutout": _image_cutout,
    "image.finish": _image_finish,
    "gimp.cutout": _gimp_cutout,
    "gimp.text": _gimp_text,
    "image.pixelate": _image_pixelate,
    "image.slice": _image_slice,
    "material.export": _material_export,
    "blender.collision": _blender_collision,
    "blender.script": script_step._blender_script,
    "godot.physics": _godot_physics,
    "godot.navmesh": _godot_navmesh,
    "glb.web": _glb_web,
    "terrain.generate": _terrain_generate,
    "glb.inspect": _glb_inspect,
    "glb.validate": _glb_validate,
    "glb.optimize": _glb_optimize,
    "glb.compare": _glb_compare,
    "blender.sample": _blender_sample,
    "blender.gameready": _blender_gameready,
    "blender.convert": _blender_convert,
    "blender.sprites": _blender_sprites,
    "blender.lattice": _blender_lattice,
    "blender.jiggle": _blender_jiggle,
    "blender.retarget": _blender_retarget,
    "blender.sdf_sculpt": _blender_sdf_sculpt,
    "blender.print_qa": _blender_print_qa,
    "blender.clay_sheet": _blender_clay_sheet,
    "blender.flatten": _blender_flatten,
    "blender.skills.build": _blender_skills_build,
    "blender.skills.material": _blender_skills_material,
    "blender.skills.qa": _blender_skills_qa,
    "blender.skills.export": _blender_skills_export,
    "blender.skills.run": _blender_skills_run,
    "comfykit.detect": _comfykit_check,
    "comfykit.generate": _comfykit_generate,
    "comfykit.edit": _comfykit_edit,
    "comfykit.import": _comfykit_import,
    "img2threejs.probe": _img2threejs_probe,
    "img2threejs.codegen": _img2threejs_codegen,
    "teardown.build": _teardown_build,
    "teardown.capture": _teardown_capture,
    "audio.voice": _audio_voice,
    "audio.sfx": _audio_sfx,
    "audio.source": _audio_source,
    "audio.finish": _audio_finish,
    "acestep.edit": _acestep_edit,
    "comfyforge.music": _comfyforge_music,
    "comfyforge.model3d": _comfyforge_model3d,
    "comfyforge.workflow": _comfyforge_workflow,
    "charbaby.generate": generate_character,
    "charbaby.check": check_character,
    "motion.generate": _motion_generate,
    "motion.inbetween": _motion_inbetween,
    "image.lattice": _image_lattice,
    "asset.record": _asset_record,
}


# What a declared input kind accepts. `file` stays open: audio-process takes a
# file or a folder of sounds, mesh-convert any format Blender reads, and a
# palette is a text file or a picture.
KIND_SUFFIXES = {
    "image": IMAGE_SUFFIXES | {".tif", ".tiff"},
    "mesh": MESH_SUFFIXES,
}


def _declared_kinds(recipe: dict) -> dict[str, str]:
    kinds = {}
    spec = recipe.get("input") or {}
    if spec.get("kind"):
        kinds[spec.get("name") or "input"] = spec["kind"]
    for name, item in (recipe.get("inputs") or {}).items():
        if item.get("kind"):
            kinds[name] = item["kind"]
    return kinds


def _check_kind(recipe: dict, name: str, path: Path, kind: str) -> None:
    path = Path(path)
    if kind == "directory":
        if not path.is_dir():
            raise RecipeError(f"recipe {recipe['id']} takes a folder as --input {name}=<folder>; {path} is a file")
        return
    if kind in KIND_SUFFIXES:
        accepted = KIND_SUFFIXES[kind]
        if path.is_dir() or path.suffix.lower() not in accepted:
            what = "a folder" if path.is_dir() else (path.suffix.lower() or "a file without an extension")
            hint = " (convert other formats with mesh-convert)" if kind == "mesh" else ""
            raise RecipeError(f"input {name!r} of recipe {recipe['id']} must be {'an' if kind == 'image' else 'a'} {kind} "
                              f"file ({', '.join(sorted(accepted))}); got {what}{hint}")


def _check_inputs(recipe: dict, inputs: dict[str, Path]) -> None:
    spec = recipe.get("input") or {}
    if spec.get("required"):
        name = spec.get("name", "input")
        if name not in inputs:
            raise RecipeError(f"recipe {recipe['id']} requires --input {name}=<path>")
    for name, item in (recipe.get("inputs") or {}).items():
        if item.get("required") and name not in inputs:
            raise RecipeError(f"recipe {recipe['id']} requires --input {name}=<path>")
    kinds = _declared_kinds(recipe)
    for name, path in inputs.items():
        if not Path(path).exists():
            raise RecipeError(f"input {name!r} does not exist: {path}")
        # Only declared names are checked, so direct API callers passing an
        # extra name keep working; the CLI rejects undeclared names itself.
        if name in kinds:
            _check_kind(recipe, name, path, kinds[name])


def _voice_needs(params: dict) -> list[str]:
    runtime = audio.ENGINE_RUNTIME.get(str(params.get("engine") or "qwen3-tts"), "speech")
    # Kokoro's words are checked by Whisper, which lives in the speech runtime;
    # without it the transcript check is NOT_TESTED, so it is optional there.
    return [f"audio-{runtime}"] + (["audio-speech?"] if params.get("check", True) and runtime != "speech" else [])


# What each step calls. A dry run lists these, so a new step must be entered
# here (the tests compare this table with recipes.STEP_NAMES). A trailing "?"
# marks a checker the step uses only when present (the official validator,
# CLAP, Whisper for Kokoro): it is listed, but a real run does not wait for it.
# Every other entry is required: a real run refuses to start without it.
STEP_PROVIDERS = {
    "image.inspect": ["pillow"], "image.thumbnail": ["pillow"],
    "image.convert": lambda params: ["pillow"] + (["imagemagick"] if params.get("format") == "dds" else []),
    "image.pack_orm": ["pillow"], "image.atlas": ["pillow"],
    "image.tileable": ["pillow"], "image.pbr": ["pillow"], "image.cutout": ["pillow"], "image.finish": ["pillow"],
    "image.lattice": ["pillow"],
    "gimp.cutout": ["gimp"], "gimp.text": ["gimp"],
    "image.pixelate": ["pillow"], "image.slice": ["pillow"],
    "material.export": ["material-maker", "pillow"],
    "godot.physics": ["godot"],
    "godot.navmesh": ["godot"],
    "glb.web": ["gltfpack"],
    "terrain.generate": lambda params: ["godot?"] + (["terrain3d", "godot"] if str(params.get("target") or "") == "godot" else []),
    "glb.inspect": [], "glb.validate": ["gltf-validator?", "eyeproof?"], "glb.optimize": ["gltf-transform"], "glb.compare": [],
    "blender.sample": ["blender"], "blender.gameready": ["blender"], "blender.convert": ["blender"],
    "blender.sprites": ["blender", "pillow"],
    "blender.lattice": ["blender", "pillow"],
    "blender.jiggle": ["blender", "pillow"],
    "blender.retarget": ["blender", "blender-skills", "pillow"],
    "blender.sdf_sculpt": lambda params: ["blender"] + (["pillow?"] if params.get("previews", True) else []),
    "blender.print_qa": lambda params: ["blender"] if str(params.get("profile") or "print") == "print" else [],
    "blender.clay_sheet": ["blender", "pillow?"],
    "blender.flatten": ["blender"],
    "blender.collision": ["blender"],
    "blender.script": ["blender"],
    **{f"blender.skills.{name}": ["blender-skills", "blender"] for name in ("build", "material", "qa", "export", "run")},
    "comfykit.detect": ["comfy-forge"], "comfykit.generate": ["comfy-forge"], "comfykit.import": ["comfy-forge"],
    "comfykit.edit": ["comfy-forge"],
    "comfyforge.music": lambda params: ["comfy-forge"] + (["audio-sfx?"] if params.get("check", True) else []),
    "comfyforge.model3d": ["comfy-forge"],
    "comfyforge.workflow": ["comfy-forge"],
    "charbaby.generate": ["charbaby", "blender"],
    "charbaby.check": [],
    "motion.generate": ["kimodo", "pillow?"],
    "motion.inbetween": ["motionbricks", "pillow?"],
    "img2threejs.probe": ["img2threejs"], "img2threejs.codegen": ["img2threejs"],
    "teardown.build": ["teardown", "node"],
    "teardown.capture": lambda params: ["teardown", "node"] + ([] if str(params.get("stills") or "").strip() else ["ffmpeg"]),
    "audio.voice": _voice_needs,
    "audio.sfx": ["audio-sfx"], "audio.source": [], "audio.finish": ["ffmpeg"],
    "acestep.edit": ["ace-step", "ffmpeg", "audio-sfx?"],
    "asset.record": [],
}


def needs(recipe: dict, params: dict) -> tuple[list[str], list[str]]:
    """(required, optional) provider ids for a recipe with these params."""
    required: list[str] = []
    optional: list[str] = []
    for step in recipe["steps"]:
        entry = STEP_PROVIDERS.get(step, [])
        for item in (entry(params) if callable(entry) else entry):
            name, soft = (item[:-1], True) if item.endswith("?") else (item, False)
            bucket = optional if soft else required
            if name not in bucket:
                bucket.append(name)
    optional = [name for name in optional if name not in required]
    return required, optional


def plan(recipe: dict, inputs: dict[str, Path], params: dict, project: Project | None = None) -> dict:
    providers_now = {item["id"]: item for item in providers.detect(project)}
    required, optional = needs(recipe, params)
    return {
        "recipe": recipe["id"],
        "asset": None,
        "inputs": {name: str(path) for name, path in inputs.items()},
        "params": params,
        "steps": recipe["steps"],
        "providers": {item: providers_now.get(item) for item in sorted(set(required) | set(optional))},
        "optional_providers": sorted(optional),
        "dry_run": True,
    }


def _check_params(recipe: dict, params: dict, inputs: dict | None = None) -> None:
    """Parameter ranges a step would refuse, refused before an asset or job exists (exit 2)."""
    if "charbaby.generate" in recipe.get("steps", []) and int(params.get("timeout", 3600)) <= 0:
        raise RecipeError("character-generate timeout must be positive")
    if "blender.script" in recipe.get("steps", []):
        script_step.check_params(params)
    if "audio.finish" in recipe.get("steps", []):
        try:
            audio.check_finish(params)
        except audio.AudioError as exc:
            raise RecipeError(f"recipe {recipe['id']}: {exc}") from None
    if "acestep.edit" in recipe.get("steps", []):
        try:
            acestep.request_for(params)
        except acestep.AceStepError as exc:
            raise RecipeError(str(exc)) from exc
    if "motion.inbetween" in recipe.get("steps", []):
        try:
            motionbricks.request_for(params, "to" in (inputs or {}))
        except motionbricks.MotionBricksError as exc:
            raise RecipeError(str(exc)) from exc
    if "comfyforge.workflow" in recipe.get("steps", []):
        workflow_params(params)
        if not str(params.get("workflow") or "").strip() and not (inputs or {}).get("graph"):
            raise RecipeError("name a workflow (--set workflow=NAME) or pass its file (--input graph=FILE.json)")
    if "blender.gameready" in recipe.get("steps", []):
        try:
            gameready.resolve_budget(str(params.get("budget") or "game"), int(params.get("tris") or 0),
                                     int(params.get("texture") or 0))
            gameready.bake_mode(params.get("bake"))
        except ValueError as exc:
            raise RecipeError(f"recipe {recipe['id']}: {exc}") from None
    if "teardown.capture" in recipe.get("steps", []):
        from types import SimpleNamespace

        try:
            _teardown_capture_args(SimpleNamespace(params=params))
        except RunFailed as exc:
            raise RecipeError(f"recipe {recipe['id']}: {exc}") from None
    for step, three_dimensional in (("blender.lattice", True), ("image.lattice", False)):
        if step in recipe.get("steps", []):
            try:
                lattice.validate_params(params, three_dimensional=three_dimensional)
            except lattice.LatticeError as exc:
                raise RecipeError(f"recipe {recipe['id']}: {exc}") from None
    if "terrain.generate" in recipe.get("steps", []):
        from .steps.terrain import settings as terrain_settings

        try:
            terrain_settings(params)
        except RunFailed as exc:
            raise RecipeError(f"recipe {recipe['id']}: {exc}") from None
    if "blender.jiggle" in recipe.get("steps", []):
        try:
            lattice.validate_jiggle_params(params)
        except lattice.LatticeError as exc:
            raise RecipeError(f"recipe {recipe['id']}: {exc}") from None
    if "blender.retarget" in recipe.get("steps", []):
        # Usage errors (exit 2) before any job or Blender start, like every other parameter.
        try:
            _retarget_frames(params.get("frames"))
            _retarget_scale(params.get("bvh_scale"))
        except RunFailed as exc:
            raise RecipeError(f"recipe {recipe['id']}: {exc}") from None
    for step, check in (("blender.sdf_sculpt", _sdf_sculpt_args),
                        ("blender.clay_sheet", lambda p: (_views_param(p, "front,q34,side,back,closeup", CLAY_VIEWS),
                                                          _num_param(p, "closeup", 0.82, 0.05, 0.98))),
                        ("blender.flatten", lambda p: (_num_param(p, "decimate", 0.3, 0.0, 1.0),
                                                       _num_param(p, "emission_cap", 5.0, 0.0, 1000.0)))):
        if step in recipe.get("steps", []):
            try:
                check(params)
            except RunFailed as exc:
                raise RecipeError(f"recipe {recipe['id']}: {exc}") from None
    if "comfykit.edit" in recipe.get("steps", []):
        try:
            lattice.validate_mask_params(params)
        except lattice.LatticeError as exc:
            raise RecipeError(f"recipe {recipe['id']}: {exc}") from None
        creativity = str(params.get("creativity") or "").strip()
        if creativity:
            try:
                strength = float(creativity)
            except ValueError:
                raise RecipeError(f"recipe {recipe['id']}: creativity must be a number from 0 to 1, "
                                  f"got {creativity!r}") from None
            if not 0.0 <= strength <= 1.0:
                raise RecipeError(f"recipe {recipe['id']}: creativity must be from 0 to 1, got {creativity}")


def _check_providers(recipe: dict, params: dict, project: Project) -> None:
    """Refuse a real run before anything is created when a step's required
    provider is missing, instead of failing after an hour of earlier steps."""
    required, _ = needs(recipe, params)
    missing = []
    for provider_id in required:
        item = providers.get(provider_id, project)
        if not item.get("available"):
            missing.append(f"{provider_id} is unavailable: {item.get('reason') or 'not installed'}")
    if missing:
        raise ProviderMissing(f"recipe {recipe['id']} cannot run: " + "; ".join(missing))


def execute(project: Project, recipe: dict, inputs: dict[str, Path], params: dict, name: str | None = None, dry_run: bool = False,
            job: Job | None = None):
    # Every step and asset.record see the same provider facts, probed once.
    # `job` is a record the caller already wrote (a detached run's QUEUED
    # record, so the caller had an id to poll before this process started).
    if job is not None and job.data.get("status") in ("QUEUED", "RUNNING"):
        job.data["status"] = "RUNNING"
        job.data["pid"] = os.getpid()
        job.save()
    try:
        with providers.snapshot():
            return _execute(project, recipe, inputs, params, name, dry_run, job)
    except KeyboardInterrupt:
        if job is not None and job.data.get("status") in ("QUEUED", "RUNNING"):
            job.finish("CANCELLED", "interrupted by the user")
        raise
    except Exception:
        # A failure before _execute's own handling (input/parameter/provider
        # checks) must still close a job the caller is waiting on.
        if job is not None and job.data.get("status") in ("QUEUED", "RUNNING"):
            job.finish("FAILED", "the run stopped before its first step (see `status` and the run log)")
        raise


def _execute(project: Project, recipe: dict, inputs: dict[str, Path], params: dict, name: str | None, dry_run: bool, job: Job | None = None):
    _check_inputs(recipe, inputs)
    _check_params(recipe, params, inputs)
    if dry_run:
        return plan(recipe, inputs, params, project), None, None
    _check_providers(recipe, params, project)

    # Name the asset after what went in, so a folder of results is readable.
    # A `name` the caller chose (a voice line, an effect, a track) names the
    # asset; otherwise the first input does, and with neither the recipe does.
    chosen = str(params.get("name") or "").strip()
    if chosen and chosen == str((recipe.get("params", {}).get("name") or {}).get("default") or "") and inputs:
        chosen = ""
    asset = project.create_asset(name or chosen or (asset_name(recipe, inputs) if inputs else recipe["id"]), recipe["id"], params)
    copied: dict[str, Path] = {}
    sources: dict[str, dict] = {}
    for input_name, path in inputs.items():
        kind = "directory" if Path(path).is_dir() else "image" if Path(path).suffix.lower() in IMAGE_SUFFIXES else "mesh" if Path(path).suffix.lower() in MESH_SUFFIXES else "file"
        sources[input_name] = {"original": str(Path(path).resolve()), "kind": kind}
    if job is None:
        try:
            job = Job.create(project, recipe["id"], params, asset.id, sources)
        except Exception:
            # The folder was just created by this call; remove it rather than leave
            # an asset with no job.
            shutil.rmtree(asset.folder, ignore_errors=True)
            raise
    else:
        job.data["asset"] = asset.id
        job.data["sources"] = sources
        job.save()
    ctx = Context(project, asset, job, recipe, inputs, params, copied)

    def waiting(text: str) -> None:
        job.data["waiting"] = text or None
        job.log(f"[WAIT] {text}" if text else "[WAIT] over")
        job.save()

    audio.on_gpu_wait, audio.gpu_job = waiting, f"{recipe['id']} job {job.id}"
    try:
        for input_name, path in inputs.items():
            if sources[input_name]["kind"] == "directory":
                continue
            record = asset.add_input(path, sources[input_name]["kind"])
            copied[input_name] = project.root / record["path"]
        for step in recipe["steps"]:
            handler = HANDLERS.get(step)
            if handler is None:
                raise RunFailed(f"no handler for {step}")
            gpuwatch.take()
            job.begin(step)
            try:
                result = handler(ctx)
            finally:
                # Recorded on a failed step too: a stall is when it matters most.
                _gpu_tenants(ctx)
            status = result.get("status", "PASS")
            job.finish_step(step, "OK" if status in ("PASS", "WARNING", "NOT_TESTED") else "FAIL", result.get("detail", ""), outcome=status)
            if status == "FAIL":
                # The step ran and what it made failed its checks: exit 5, not 6.
                raise ValidationFailed(f"{step} failed: {result.get('detail', '')}")
        asset.manifest["status"] = "COMPLETE"
        asset.save()
        job.finish("SUCCEEDED")
        return job, asset, ctx
    except (RunFailed, StoreError, RecipeError, images.ImageError, adapters.AdapterError, gimp.GimpError, GlbError, OSError) as exc:
        message = str(exc) or type(exc).__name__
        _mark_failed(asset, ctx.validation)
        job.step("failed", "FAIL", message)
        job.finish("FAILED", message)
        exc.job = job  # the CLI reports the job record with the error
        raise
    except KeyboardInterrupt:
        # The user stopped it. The job ends CANCELLED (the schema's reserved
        # state) instead of RUNNING forever; the asset stays INCOMPLETE.
        job.step("cancelled", "FAIL", "interrupted by the user")
        job.finish("CANCELLED", "interrupted by the user")
        raise
    except Exception as exc:
        # External tools and parsers can raise ordinary exceptions; a job must
        # still finish FAILED with the real type and message instead of hanging
        # in RUNNING.
        message = f"unexpected {type(exc).__name__}: {exc}"
        _mark_failed(asset, ctx.validation)
        job.step("failed", "FAIL", message)
        job.finish("FAILED", message)
        failure = RunFailed(message)
        failure.job = job
        raise failure from exc
    finally:
        audio.on_gpu_wait, audio.gpu_job = None, ""
