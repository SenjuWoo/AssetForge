"""Motion clips: from words through Kimodo, between poses through MotionBricks.

Moved out of runner.py unchanged; runner.HANDLERS maps step names to these functions.
"""

from __future__ import annotations

from .. import audio, bvh, motion, motionbricks
from ..util import safe_name
from .base import Context, RunFailed


def _clip_sheet(ctx: Context, clip, made: list | None = None) -> None:
    """A picture of the clip and the open question it answers; Pillow draws it, so without Pillow only the question stays."""
    picture = ctx.asset.path("previews", f"{clip.stem}-motion.png")
    try:
        bvh.sheet(clip, picture, made=made)
        ctx.artifact(picture, "preview", "the clip from front, side and above", save=False)
        where = f"look at previews/{picture.name}"
    except (ImportError, bvh.BvhError) as exc:
        where = f"no picture ({exc}); look at the clip in an engine or Blender"
    ctx.validation.append({"artifact": clip.name, "id": "MOTION-VISUAL", "status": "NOT_TESTED",
                           "detail": f"nobody judged the movement yet: {where}"})


def _motion_generate(ctx: Context) -> dict:
    prompt = str(ctx.params.get("prompt") or "")
    model = str(ctx.params.get("model") or motion.DEFAULT_MODEL)
    try:
        duration, samples = motion.check_args(prompt, ctx.params.get("duration", "5.0"),
                                              ctx.params.get("samples", 1), model,
                                              str(ctx.params.get("text_encoder_device") or "cpu"))
    except motion.MotionError as exc:
        raise RunFailed(str(exc)) from exc
    work = ctx.asset.path("work", "motion").resolve()
    try:
        work.relative_to(ctx.project.root.resolve())
    except ValueError as exc:
        raise RunFailed("refusing to write motion work outside the project") from exc
    try:
        result = motion.generate(prompt, duration=duration, samples=samples,
                                 seed=ctx.params.get("seed", 0), model=model,
                                 text_encoder_device=str(ctx.params.get("text_encoder_device") or "cpu"),
                                 out_dir=work, stem="motion",
                                 timeout=int(ctx.params.get("timeout") or 3600))
    except motion.MotionError as exc:
        raise RunFailed(str(exc)) from exc
    for path in result["files"]:
        role = "motion-bvh" if path.suffix.lower() == ".bvh" else "motion-npz"
        ctx.artifact(path, role, path.name, save=False)
        if role == "motion-bvh":
            _clip_sheet(ctx, path)
    ctx.asset.save()
    ctx.report("motion-generation.json", {k: result[k] for k in ("prompt", "duration", "samples", "seed", "model", "text_encoder_device")}
               | {"files": [p.name for p in result["files"]], "argv": result["argv"]})
    detail = (f"generated {len(result['files'])} file(s) with {model} from {prompt.strip()!r} "
              f"({duration} s, {samples} sample(s), seed {result['seed'] or 'random'}); "
              "SOMA-77 skeleton — put it on your character with motion-retarget before engine use")
    ctx.validation.append({"artifact": None, "id": "MOTION-001", "status": "PASS", "detail": detail})
    return {"status": "PASS", "detail": detail}


def _motion_inbetween(ctx: Context) -> dict:
    clips = {"source": ctx.input("source")}
    if "to" in ctx.copied:
        clips["to"] = ctx.input("to")
    try:
        request = motionbricks.request_for(ctx.params, "to" in clips)
        motionbricks.fit(request, {name: bvh.seconds(bvh.read(path)) for name, path in clips.items()})
        stem = safe_name(str(ctx.params.get("name") or "").strip() or f"{clips['source'].stem}-{request['mode']}")
        out = ctx.asset.path("outputs", f"{stem}.bvh")
        facts = motionbricks.inbetween(request, clips, out, ctx.asset.path("work", "motionbricks"),
                                       timeout=float(ctx.params.get("timeout") or 1800))
    except (motionbricks.MotionBricksError, bvh.BvhError, audio.AudioError) as exc:
        raise RunFailed(str(exc)) from exc
    ctx.outputs["bvh"] = out
    ctx.artifact(out, "motion-bvh", out.name, save=False)
    _clip_sheet(ctx, out, facts.get("generated"))
    ctx.asset.save()
    ctx.report(f"{stem}-motion.json", {**facts, "request": request})
    # A walk's own step jumps by centimetres from frame to frame, an idle by a millimetre: the clips set the measure.
    own, seam = float(facts["clip_jump_cm"]), float(facts["seam_jump_cm"])
    allowed = max(1.0, 1.5 * own)
    ctx.validation.append({"artifact": out.name, "id": "MOTION-SEAM", "status": "PASS" if seam <= allowed else "WARNING",
                           "detail": f"the largest frame-to-frame jolt at a seam is {seam:.2f} cm; the clips themselves reach {own:.2f} cm "
                                     f"(warns above {allowed:.2f} cm)"})
    slide = facts.get("planted_foot_slide_cm_s")
    ctx.validation.append({"artifact": out.name, "id": "MOTION-FEET",
                           "status": "NOT_TESTED" if slide is None else "PASS" if slide <= 25 else "WARNING",
                           "detail": "no foot was planted in the generated part" if slide is None else
                                     f"planted feet slide {slide:g} cm/s on average in the generated part (warns above 25)"})
    wrong = float(facts["readback_error_cm"])
    status = "PASS" if wrong < 0.1 else "FAIL"
    ctx.validation.append({"artifact": out.name, "id": "MOTION-READBACK", "status": status,
                           "detail": f"the written file reads back within {wrong:g} cm of the generated poses"})
    return {"status": status,
            "detail": f"{request['mode']}: {facts['seconds']:g} s, {facts['generated_frames']} of {facts['frames']} frames generated in "
                      f"{facts['generations']} gap(s); SOMA skeleton, put it on your character with motion-retarget"}
