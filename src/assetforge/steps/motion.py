"""Text-to-motion through Kimodo.

Moved out of runner.py unchanged; runner.HANDLERS maps step names to these functions.
"""

from __future__ import annotations

from .. import motion
from .base import Context, RunFailed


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
    ctx.asset.save()
    ctx.report("motion-generation.json", {k: result[k] for k in ("prompt", "duration", "samples", "seed", "model", "text_encoder_device")}
               | {"files": [p.name for p in result["files"]], "argv": result["argv"]})
    detail = (f"generated {len(result['files'])} file(s) with {model} from {prompt.strip()!r} "
              f"({duration} s, {samples} sample(s), seed {result['seed'] or 'random'}); "
              "SOMA-77 skeleton — put it on your character with motion-retarget before engine use")
    ctx.validation.append({"artifact": None, "id": "MOTION-001", "status": "PASS", "detail": detail})
    return {"status": "PASS", "detail": detail}
