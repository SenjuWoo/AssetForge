"""Audio steps: voice lines, sound effects, existing audio, finishing and measurement, and music through comfy-forge.

Moved out of runner.py unchanged; runner.HANDLERS maps step names to these functions.
"""

from __future__ import annotations

import json
import re
import shutil

from pathlib import Path

from .. import acestep, adapters, audio, audioedit, comfybackend, musiccheck, providers, soundkind
from ..util import run
from .base import _num_param, _provider, Context, ProviderMissing, RunFailed


# --------------------------------------------------------------------- audio
# CLAP cosine between the prompt and the sound. Calibrated 2026-11-13 on six
# MOSS takes: their own prompts scored 0.29-0.49, four unrelated prompts at
# most 0.26 and mostly under 0.18; see docs/AUDIO.md.
CLAP_PASS = soundkind.MATCH_PASS
CLAP_WARN = soundkind.MATCH_WARN


def _audio_runtime(ctx: Context, engine: str) -> str:
    runtime = audio.ENGINE_RUNTIME[engine]
    _provider(ctx, f"audio-{runtime}")
    return runtime


def _audio_work(ctx: Context, name: str) -> Path:
    work = ctx.asset.path("work", name).resolve()
    try:
        work.relative_to(ctx.project.root.resolve())
    except ValueError as exc:
        raise RunFailed("refusing to write audio work outside the project") from exc
    return work


# Seconds of worker time allowed per take when the timeout is left at its
# default. MOSS made 117 takes in about 30 minutes (15 s each); model loading
# and the checks come on top.
SECONDS_PER_TAKE = 120


def _worker_timeout(ctx: Context, takes_total: int) -> float:
    """The worker runs the whole batch in one process. A timeout the caller
    set is kept; the recipe default grows with the batch, so a long prompt
    list is not killed at the hour mark after most of it was made."""
    given = float(ctx.params.get("timeout") or 3600)
    default = float((ctx.recipe.get("params", {}).get("timeout") or {}).get("default") or 3600)
    return max(given, float(SECONDS_PER_TAKE * takes_total)) if given == default else given


def _audio_lines(ctx: Context, input_name: str, text_param: str) -> list[dict]:
    path = ctx.copied.get(input_name)
    try:
        return audio.load_lines(path, str(ctx.params.get(text_param) or ""), str(ctx.params.get("name") or ""))
    except (audio.AudioError, ValueError) as exc:
        raise RunFailed(str(exc)) from exc


def _repeats(heard) -> bool:
    """Whisper's tell for a take with no speech in it (a drone, a hum, a loop):
    one short phrase heard over and over ('Thank you. Thank you. Thank you.')."""
    words = re.findall(r"[a-z']+", str(heard or "").lower())
    for size in (1, 2, 3):
        for start in range(0, max(0, len(words) - size * 3) + 1):
            phrase = words[start:start + size]
            if phrase and all(words[start + size * k:start + size * (k + 1)] == phrase for k in range(1, 3)):
                return True
    return False


def _asr_check(name: str, similarity, heard) -> dict:
    if similarity is None:
        return {"artifact": name, "id": "AUDIO-ASR", "status": "NOT_TESTED", "detail": "nonverbal line: no words to compare"}
    status = "PASS" if similarity >= 0.85 else "WARNING" if similarity >= 0.6 else "FAIL"
    detail = f"Whisper heard {heard!r} ({similarity:.0%} word match)"
    if status != "PASS" and _repeats(heard):
        detail += "; a phrase repeated like this usually means the take holds no speech (a drone or a loop)"
    return {"artifact": name, "id": "AUDIO-ASR", "status": status, "detail": detail}


def _clap_check(name: str, score: float, takes: int, what: str = "prompt match") -> dict:
    status = "PASS" if score >= CLAP_PASS else "WARNING" if score >= CLAP_WARN else "FAIL"
    return {"artifact": name, "id": "AUDIO-CLAP", "status": status,
            "detail": f"CLAP {what} {score:.2f} (pass >= {CLAP_PASS}, best of {takes})"}


def _sfx_check(name: str, take: dict, takes: int) -> dict:
    """AUDIO-CLAP of a sound effect, from what soundkind.judge made of the take."""
    judged = take["judged"]
    return {"artifact": name, "id": "AUDIO-CLAP", "status": judged["status"], "detail": f"{judged['detail']}; best of {takes}"}


def _take_rank(take: dict) -> tuple:
    return (take.get("usable", True), soundkind.preference(take.get("judged")), take.get("score") if take.get("score") is not None else -1.0)


def _alternates(item: dict, best: str, check=None) -> list[dict]:
    """The other takes of one item, best first, for audio.finish to use when
    the chosen take cannot be finished (silent after trimming, or FFmpeg
    refuses it). Each carries its own score and evidence."""
    out = []
    for take in sorted((t for t in item.get("takes") or [] if t.get("path") and t["path"] != best), key=_take_rank, reverse=True):
        entry = {"path": take["path"], "seed": take.get("seed"), "score": take.get("score")}
        entry.update(check(take) if check else {})
        out.append(entry)
    return out


def _thin(found: list[dict]) -> str:
    """Why a finished sound is too empty to use, or ''."""
    level = next((check for check in found if check["id"] == "AUDIO-004"), {})
    return level["detail"] if level.get("status") == "WARNING" and "limited the gain" in level.get("detail", "") else ""


def _record_takes(ctx: Context, result: dict, work: Path) -> None:
    try:
        for item in result.get("items", []):
            for take in item.get("takes", []):
                path = Path(take["path"])
                if path.is_file():
                    ctx.artifact(path, "audio-take", f"takes/{path.name}", save=False)
        for audition in result.get("auditions") or []:
            path = Path(audition["path"])
            if path.is_file():
                ctx.artifact(path, "audio-take", f"takes/{path.name}", save=False)
        reference = result.get("reference_audio")
        if reference and Path(reference).is_file() and Path(reference).resolve().is_relative_to(work):
            ctx.artifact(Path(reference), "audio-reference", "reference voice", save=False)
    finally:
        ctx.asset.save()
    ctx.report("audio-generation.json", {k: v for k, v in result.items() if k != "traceback"})


def _audio_voice(ctx: Context) -> dict:
    engine = str(ctx.params.get("engine") or "qwen3-tts")
    if engine not in audio.SPEECH_ENGINES:
        raise RunFailed(f"engine must be one of {', '.join(audio.SPEECH_ENGINES)}")
    runtime = _audio_runtime(ctx, engine)
    lines = _audio_lines(ctx, "lines", "text")
    reference = ctx.copied.get("reference")
    ref_text = str(ctx.params.get("ref_text") or "").strip()
    if reference is not None and engine == "kokoro":
        raise RunFailed("kokoro speaks with preset voices; use engine=qwen3-tts or dia to clone a reference")
    if reference is not None and not ref_text:
        raise RunFailed("set ref_text to the exact words spoken in the reference recording")
    if engine == "qwen3-tts" and reference is None and not str(ctx.params.get("voice") or "").strip():
        raise RunFailed('describe the voice with --set voice="..." (Qwen3-TTS designs it), or pass --input reference=<wav> with ref_text')
    check = bool(ctx.params.get("check", True))
    work = _audio_work(ctx, "voice")
    takes = int(ctx.params.get("takes") or 0) or (1 if engine == "kokoro" else 3)
    request = {
        "job": "speech", "engine": engine, "out_dir": str(work), "items": lines,
        "voice": str(ctx.params.get("voice") or ("af_heart" if engine == "kokoro" else "")),
        "language": str(ctx.params.get("language") or "English"),
        "reference_text": str(ctx.params.get("reference_text") or ""),
        "ref_audio": str(reference) if reference is not None else "", "ref_text": ref_text,
        "takes": takes, "seed": int(ctx.params.get("seed") or 0), "speed": str(ctx.params.get("speed") or "1.0"),
        "asr": check and runtime == "speech",
    }
    try:
        result = audio.run_worker(runtime, request, work, timeout=_worker_timeout(ctx, len(lines) * takes))
        if check and runtime != "speech" and providers.get("audio-speech", ctx.project).get("available"):
            # Kokoro has its own runtime; Whisper lives in the speech runtime.
            heard = audio.run_worker("speech", {"job": "transcribe", "engine": "asr", "language": request["language"],
                                                "items": [{"name": i["name"], "text": i["text"], "path": i["best"]} for i in result["items"]]},
                                     work / "asr", timeout=1800)
            by_name = {i["name"]: i for i in heard["items"]}
            for item in result["items"]:
                item.update({k: by_name[item["name"]][k] for k in ("asr_text", "asr_similarity")})
            result["asr"] = True
    except audio.AudioError as exc:
        raise RunFailed(str(exc)) from exc
    _record_takes(ctx, result, work)
    _worker_warnings(ctx, result)
    items = []
    for item in result["items"]:
        entry = {"name": item["name"], "source": Path(item["best"]), "text": item["text"], "kind": "speech",
                 "seed": item["seed"], "score": item["score"]}
        asr = result.get("asr")
        if asr:
            entry["asr"] = _asr_check(item["name"], item.get("asr_similarity"), item.get("asr_text"))
        # Kokoro is transcribed afterwards from its best take only, so its other takes carry no ASR evidence.
        entry["alternates"] = _alternates(item, item["best"], lambda t, n=item["name"], asr=asr: (
            {"asr": _asr_check(n, t.get("asr_similarity"), t.get("asr_text"))} if asr and "asr_text" in t else {}))
        items.append(entry)
    ctx.outputs["audio_items"] = items
    ctx.outputs["audio_kind"] = "speech"
    if not result.get("asr"):
        ctx.validation.append({"artifact": None, "id": "AUDIO-ASR", "status": "NOT_TESTED",
                               "detail": "transcript check off or the speech runtime is missing"
                                         + (f": {result.get('asr_error')}" if result.get("asr_error") else "")})
    ref = result.get("reference") or {}
    detail = f"{len(items)} line(s) with {engine}, {takes} take(s) each"
    if ref.get("designed"):
        detail += f"; voice designed from the description (reference seed {ref.get('seed')})"
    return {"status": "PASS", "detail": detail}


def _worker_warnings(ctx: Context, result: dict) -> None:
    for note in result.get("warnings") or []:
        ctx.validation.append({"artifact": None, "id": "AUDIO-VRAM", "status": "WARNING", "detail": str(note)})


def _sfx_limits(ctx: Context) -> dict:
    """The limits of soundkind.judge as the caller set them, checked before a model loads."""
    limits = {name: _num_param(ctx.params, name, default, 0, len(soundkind.KINDS) if name == "kind_top" else 60 if name == "break_seconds" else 1)
              for name, default in soundkind.LIMITS.items()}
    if limits["match_warn"] > limits["match_pass"]:
        raise RunFailed(f"match_warn ({limits['match_warn']:g}) must not be above match_pass ({limits['match_pass']:g})")
    return limits


def _sfx_kind(ctx: Context, item: dict) -> str:
    kind = str(item.get("kind") or ctx.params.get("kind") or "")
    for word in (word.strip() for word in kind.split(",")):
        if re.fullmatch(r"\w*_\w*", word) and word.lower() not in soundkind.KINDS:
            raise RunFailed(f"no kind of sound is called {word!r}; there are {', '.join(soundkind.KINDS)}, or describe it in plain words")
    return kind


def _judge_takes(result: dict, said: dict[str, str], kinds: dict[str, list[str]], limits: dict) -> None:
    """Judge every take the worker scored, and choose each item's best again where a kind of sound was asked for.
    `said` is each item's own `kind`: the worker ranked every item against all of them, but an item is judged on the
    list and its own words, so another entry of the file changes nothing."""
    for item in result["items"]:
        takes = item.get("takes") or []
        named, listed = soundkind.named(said[item["name"]]), soundkind.texts(said[item["name"]])
        for take in takes:
            scores = take.pop("kinds", None)        # all of them stay in the worker's own result.json
            scores = {name: score for name, score in scores.items() if name in listed} if scores else None
            if take.get("clap") is not None:
                take["judged"] = soundkind.judge(kinds[item["name"]], float(take["clap"]), scores, take.get("signal"), limits, named)
        best = next((take for take in takes if take["path"] == item["best"]), None)
        if any(take.get("judged", {}).get("rank") for take in takes):
            best = max(takes, key=_take_rank)
            other = [take for take in takes if take.get("usable", True) and (take.get("judged") or {}).get("unheard")]
            if other and best["judged"]["status"] == "PASS" and float(best["clap"]) < limits["match_pass"]:
                # One take has the kind, another has the prompt, and the kind may have been read wrong: never a plain PASS.
                # The kind wins, unless the prompt match alone would fail its take and nothing else speaks against the other.
                kind, words = best, max(other, key=lambda take: (not take["judged"]["thin"], _take_rank(take)))
                if float(kind["clap"]) < limits["match_warn"] and not words["judged"]["thin"]:
                    best = words
                    best["judged"]["detail"] += f"; the take with seed {kind.get('seed')} sounds like {kind['judged']['kind']} at prompt match {kind['clap']:.2f}: listen to both"
                else:
                    best["judged"]["detail"] += f"; the take with seed {words.get('seed')} has a prompt match of {words['clap']:.2f} and does not sound like {kind['judged']['kind']}: listen to both"
                best["judged"]["status"] = "WARNING"
            item.update({key: best.get(key) for key in ("seed", "score", "clap", "stats")}, best=best["path"])
        if best and best.get("judged"):
            item["judged"] = best["judged"]
        elif item.get("clap") is not None:
            item["judged"] = soundkind.judge(kinds[item["name"]], float(item["clap"]), None, None, limits)


def _audio_sfx(ctx: Context) -> dict:
    runtime = _audio_runtime(ctx, "moss-sfx")
    lines = _audio_lines(ctx, "prompts", "prompt")
    work = _audio_work(ctx, "sfx")
    takes = int(ctx.params.get("takes") or 3)
    limits, check = _sfx_limits(ctx), bool(ctx.params.get("check", True))
    said = {line["name"]: _sfx_kind(ctx, line) for line in lines}
    kinds = {line["name"]: soundkind.asked(line["text"], said[line["name"]]) for line in lines}
    request = {
        "job": "sfx", "engine": "moss-sfx", "out_dir": str(work), "items": lines, "takes": takes,
        "seed": int(ctx.params.get("seed") or 0), "seconds": str(ctx.params.get("seconds") or "3"),
        "steps": int(ctx.params.get("steps") or 100), "cfg": str(ctx.params.get("cfg") or "4.0"),
        "clap": check, "kinds": soundkind.texts(",".join(said.values())) if check and any(kinds.values()) else {},
    }
    try:
        result = audio.run_worker(runtime, request, work, timeout=_worker_timeout(ctx, len(lines) * takes))
    except audio.AudioError as exc:
        raise RunFailed(str(exc)) from exc
    _judge_takes(result, said, kinds, limits)
    result["limits"] = limits
    _record_takes(ctx, result, work)
    _worker_warnings(ctx, result)
    if result.get("kinds_error"):
        ctx.validation.append({"artifact": None, "id": "AUDIO-CLAP", "status": "NOT_TESTED",
                               "detail": f"the kinds of sound could not be ranked ({result['kinds_error']}); the prompt match decided alone"})
    items = []
    for item in result["items"]:
        entry = {"name": item["name"], "source": Path(item["best"]), "text": item["text"], "kind": "sfx",
                 "seed": item["seed"], "score": item["score"]}
        if item.get("judged"):
            entry["clap"] = _sfx_check(item["name"], item, takes)
        entry["alternates"] = _alternates(item, item["best"], lambda t, n=item["name"]: (
            {"clap": _sfx_check(n, t, takes)} if t.get("judged") else {}))
        items.append(entry)
    ctx.outputs["audio_items"] = items
    ctx.outputs["audio_kind"] = "sfx"
    if not result.get("clap"):
        ctx.validation.append({"artifact": None, "id": "AUDIO-CLAP", "status": "NOT_TESTED",
                               "detail": "prompt match off" + (f": {result.get('clap_error')}" if result.get("clap_error") else "")})
    return {"status": "PASS", "detail": f"{len(items)} sound(s), {takes} take(s) each, {request['seconds']} s, {request['steps']} steps"}


def _report_items(report: Path) -> list[dict]:
    """Items from an AssetForge generation report (audio-generation.json or
    music-generation.json), so a failed or changed finish runs again from the
    takes already made instead of generating them again."""
    try:
        data = json.loads(report.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RunFailed(f"{report.name} is not readable JSON: {exc}") from exc
    music = isinstance(data, dict) and bool(data.get("best")) and isinstance(data.get("takes"), list)
    if music:
        best_take = next((t for t in data["takes"] if isinstance(t, dict) and t.get("path") == data["best"]), {})
        for take in data["takes"]:
            if isinstance(take, dict) and take.get("tempo"):
                take["checks"] = _music_checks("music", take, float(data.get("tempo_tolerance", musiccheck.TOLERANCE)))
        data = {"items": [{"name": "music", "text": data.get("tags", ""), "best": data["best"], "takes": data["takes"], "checks": best_take.get("checks"),
                           "seed": best_take.get("seed"), "score": best_take.get("clap"), "clap": best_take.get("clap")}]}
    raw = data.get("items") if isinstance(data, dict) else None
    if not isinstance(raw, list) or not raw or not all(isinstance(i, dict) and i.get("best") and i.get("name") for i in raw):
        raise RunFailed(f"{report.name} is not an AssetForge generation report (audio-generation.json or music-generation.json)")
    items = []
    for item in raw:
        best = str(item["best"])
        name = audio._item_name(str(item["name"]))
        takes = len(item.get("takes") or []) or 1
        # Carry the evidence the generation recorded for each take.
        def evidence(take: dict, name=name, takes=takes) -> dict:
            if "asr_text" in take:
                return {"asr": _asr_check(name, take.get("asr_similarity"), take.get("asr_text"))}
            if take.get("judged"):
                return {"clap": _sfx_check(name, take, takes)}
            return {**({"clap": _clap_check(name, float(take["clap"]), takes)} if take.get("clap") is not None else {}),
                    **({"checks": take["checks"]} if take.get("checks") else {})}
        kind = "music" if music else "speech" if "asr_text" in item else "sfx" if "clap" in item else "source"
        entry = {"name": name, "source": Path(best), "text": item.get("text"), "kind": kind,
                 "seed": item.get("seed"), "score": item.get("score"), "alternates": _alternates(item, best, evidence), **evidence(item)}
        found = [t for t in entry["alternates"] if Path(t["path"]).is_file()]
        if not Path(best).is_file():
            if not found:
                raise RunFailed(f"{entry['name']}: none of its takes exist any more ({Path(best).name} and {len(entry['alternates'])} other(s))")
            entry.pop("asr", None)
            entry.pop("clap", None)
            entry.pop("checks", None)
            entry.update({k: v for k, v in found[0].items() if k != "path"}, source=Path(found[0]["path"]))
            found = found[1:]
        entry["alternates"] = found
        items.append(entry)
    return items


def _notch_ready(ctx: Context) -> bool:
    """Whether to take steady tones out; what that needs is told before anything is made."""
    wanted = bool(ctx.params.get("notch"))
    if wanted and musiccheck.numpy_missing():
        raise RunFailed(f"notch=true {musiccheck.numpy_missing()}")
    return wanted


def _notched(ffmpeg: str, source: Path, staged: Path) -> tuple[Path, dict]:
    """(the sound without its steady tones, AUDIO-TONES measured again on it)."""
    samples, rate = musiccheck.read(ffmpeg, source)
    tones = musiccheck.steady_tones(samples, rate)
    if not tones:
        return source, musiccheck.tones_check(source.name, tones, musiccheck.tones_unheard(samples, rate))
    audioedit.notch(ffmpeg, source, staged, [tone["hz"] for tone in sorted(tones, key=lambda tone: -tone["over_db"])])
    return staged, musiccheck.tones_check(source.name, musiccheck.steady_tones(*musiccheck.read(ffmpeg, staged)), removed=min(len(tones), audioedit.NOTCH_MOST))


def _audio_source(ctx: Context) -> dict:
    _notch_ready(ctx)
    source = ctx.input("source")
    if source.is_file() and source.suffix.lower() == ".json":
        items = _report_items(source)
        if len({i["name"] for i in items}) != len(items):
            raise RunFailed("two items in the report share a name; the outputs would collide")
        ctx.outputs["audio_items"] = items
        ctx.outputs["audio_kind"] = "source"
        return {"status": "PASS", "detail": f"{len(items)} item(s) from the takes listed in {source.name}"}
    if source.is_dir():
        files = sorted(p for p in source.iterdir() if p.is_file() and p.suffix.lower() in audio.AUDIO_SUFFIXES)
        if not files:
            raise RunFailed(f"no audio files ({', '.join(sorted(audio.AUDIO_SUFFIXES))}) directly in {source}")
        copies = []
        try:
            for path in files:
                record = ctx.asset.add_input(path, "audio", save=False)
                copies.append(ctx.project.root / record["path"])
        finally:
            ctx.asset.save()
    else:
        if source.suffix.lower() not in audio.AUDIO_SUFFIXES:
            raise RunFailed(f"{source.name} is not an audio file AssetForge finishes")
        copies = [source]
    names = [audio._item_name(p.stem) for p in copies]
    if len(set(names)) != len(names):
        raise RunFailed("two input files share a name; rename one so the outputs do not collide")
    ctx.outputs["audio_items"] = [{"name": name, "source": p, "kind": "source"} for name, p in zip(names, copies)]
    ctx.outputs["audio_kind"] = "source"
    return {"status": "PASS", "detail": f"{len(copies)} audio file(s)"}


def _tail_check(ffmpeg: str, target: Path, cut: dict | None) -> dict:
    """AUDIO-TAIL for one finished one-shot: PASS when no second hit follows the main sound (or tail=trim cut it
    off), WARNING when one does. Times in the detail are seconds into the finished file."""
    name = target.name
    try:
        hit = audioedit.find_tail_hit(ffmpeg, target)
    except audioedit.AudioEditError as exc:
        return {"artifact": name, "id": "AUDIO-TAIL", "status": "NOT_TESTED", "detail": f"could not read the file: {exc}"}
    if hit:
        return {"artifact": name, "id": "AUDIO-TAIL", "status": "WARNING",
                "detail": f"a second hit starts at {hit['hit']:.2f} s ({hit['hit_db']:g} dB under the peak) after the sound fell "
                          f"{-hit['gap_db']:g} dB; for a one-shot pass tail=trim (ends it at {hit['cut']:.2f} s with a fade), or "
                          f"assetforge audio first-event"}
    found = (cut or {}).get("tail")
    if found:
        return {"artifact": name, "id": "AUDIO-TAIL", "status": "PASS",
                "detail": f"cut at {found['cut']:.2f} s of the take with a {cut.get('fade', 0):g} s fade, before a second hit at "
                          f"{found['hit']:.2f} s ({found['hit_db']:g} dB under the peak)"}
    return {"artifact": name, "id": "AUDIO-TAIL", "status": "PASS", "detail": "one event: no second hit after the sound dies away"}


def _audio_finish(ctx: Context) -> dict:
    items = ctx.outputs.get("audio_items")
    if not items:
        raise RunFailed("audio.finish needs audio.voice, audio.sfx or audio.source first")
    ffmpeg = _provider(ctx, "ffmpeg")["path"]
    fmt = str(ctx.params.get("format") or "ogg")
    try:
        audio.check_finish(ctx.params)
    except audio.AudioError as exc:
        raise RunFailed(str(exc)) from exc
    loudness = str(ctx.params.get("loudness") or "peak").strip()
    true_peak = float(ctx.params.get("true_peak") or "-1")
    sample_rate = int(ctx.params.get("sample_rate") or 44100)
    channels = int(ctx.params.get("channels") or 1)
    if not 8000 <= sample_rate <= 192000 or channels not in (1, 2):
        raise RunFailed("sample_rate must be 8000-192000 and channels 1 or 2")
    trim = bool(ctx.params.get("trim", True))
    # tail: what to do with a second hit after a one-shot has died away (audioedit.tail_hit). Only recipes that
    # declare the param check it; voice pauses and music rests would read as tail hits.
    tail = str(ctx.params.get("tail") or "keep")
    if tail not in ("warn", "trim", "keep"):
        raise RunFailed("tail must be warn, trim or keep")
    notch = _notch_ready(ctx)
    work = _audio_work(ctx, "finish")
    summary, failed, first, lost = [], 0, None, []
    asr_checked = asr_failed = 0
    for item in items:
        target = ctx.asset.path("outputs", f"{item['name']}.{fmt}")
        # One take that cannot be finished must not cost the batch: try the
        # item's other takes in score order, and when none works record the
        # item as failed and go on with the rest.
        chosen = {"path": str(item["source"]), "seed": item.get("seed"), "score": item.get("score"),
                  **{k: item[k] for k in ("asr", "clap", "checks", "kept") if item.get(k)}}
        used, errors = None, []
        # A click in a second of silence can match the prompt best and still never reach the asked
        # loudness: a sound that comes out thin gives the next good match its turn.
        queue, thin = [chosen, *(item.get("alternates") or [])], None
        while queue:
            take = queue.pop(0)
            source = Path(take["path"])
            cut = tones = None
            try:
                if notch:
                    source, tones = _notched(ffmpeg, source, work / f"{target.stem}.notched.wav")
                if tail == "trim" and not item.get("loop_bar"):
                    staged = work / f"{target.stem}.first-event.wav"
                    cut = audioedit.first_event(ffmpeg, source, staged)
                    if cut.get("tail"):
                        source = staged
                applied = audio.finish(ffmpeg, source, target, fmt=fmt, loudness=loudness, true_peak=true_peak,
                                       sample_rate=sample_rate, channels=channels, trim=trim,
                                       highpass=int(ctx.params.get("highpass") or 0), work=work,
                                       loop_bar=float(item.get("loop_bar") or 0.0), seamless=bool(item.get("seamless")))
                found, info = audio.checks(ffmpeg, target, loudness=loudness, true_peak=true_peak, sample_rate=sample_rate, channels=channels)
                why = _thin(found) if item.get("kind") == "sfx" and take is not thin else ""
                if why:
                    if thin is None:
                        thin = take
                        good = (chosen.get("clap") or {}).get("status")
                        queue = [t for t in queue if (t.get("clap") or {}).get("status") in (good, "PASS")]
                    errors.append(f"{Path(take['path']).name}: {why}")
                    queue = queue or [thin]
                    continue
                used = take
                break
            except (audio.AudioError, audioedit.AudioEditError) as exc:
                errors.append(f"{Path(take['path']).name}: {exc}")
                target.unlink(missing_ok=True)
                if not queue and thin is not None and take is not thin:
                    queue = [thin]
        if used is None:
            lost.append(item["name"])
            ctx.validation.append({"artifact": item["name"], "id": "AUDIO-FINISH", "status": "FAIL",
                                   "detail": f"no take could be finished: {'; '.join(errors)}"})
            summary.append({"name": item["name"], "file": None, "kind": item.get("kind"), "text": item.get("text"), "error": "; ".join(errors)})
            continue
        if used is not chosen:
            found.append({"artifact": target.name, "id": "AUDIO-TAKE", "status": "WARNING",
                          "detail": f"used {Path(used['path']).name} (score {used.get('score')}) because a better-scored take could not be finished: {'; '.join(errors)}"})
        for extra, check_id in (("asr", "AUDIO-ASR"), ("clap", "AUDIO-CLAP")):
            if used.get(extra):
                found.append(dict(used[extra], artifact=target.name))
            elif chosen.get(extra):
                # Kokoro's transcript covers its best take only; never pass that evidence on to another take.
                found.append({"artifact": target.name, "id": check_id, "status": "NOT_TESTED",
                              "detail": f"{Path(used['path']).name} was not checked; only the take that could not be finished was"})
        found += [dict(check, artifact=target.name) for check in used.get("checks") or [] if not (tones and check["id"] == tones["id"])]
        if tones:
            found.append(dict(tones, artifact=target.name))
        if used.get("kept"):
            found.append({"artifact": target.name, **_kept_check(ffmpeg, Path(used["path"]), Path(item["worked"]), used["kept"], fmt, loudness, true_peak, channels, work)})
        if item.get("lyrics"):
            found.append(dict(item["lyrics"], artifact=target.name))
        if tail != "keep" and not applied.get("loop"):
            found.append(_tail_check(ffmpeg, target, cut))
        if applied.get("loop"):
            loop = applied["loop"]
            trimmed = loop["source_bars"] - (loop["last_bar"] - loop["first_bar"] + 1)
            quiet = loop["quiet_inside"]
            found.append({"artifact": target.name, "id": "AUDIO-LOOP", "status": "WARNING" if quiet else "PASS",
                          "detail": f"{loop['bars']} bars of {loop['bar_seconds']} s ({loop['seconds']} s) from bars {loop['first_bar'] + 1}-{loop['last_bar'] + 1}"
                                    f" of {loop['source_bars']}, last bar crossfaded into the first"
                                    + (f"; {trimmed} quiet intro/outro bar(s) left out" if trimmed else "")
                                    + (f"; bars {', '.join(str(b + 1) for b in quiet)} inside the loop are quiet" if quiet else "")})
        elif item.get("requested_seconds") and info.get("seconds"):
            # ACE-Step can end a song early and pad the rest with silence,
            # which trimming removes; a game cue may need the full length.
            asked, got = float(item["requested_seconds"]), float(info["seconds"])
            found.append({"artifact": target.name, "id": "AUDIO-LENGTH", "status": "PASS" if got >= 0.9 * asked else "WARNING",
                          "detail": f"{got:.1f} s of {asked:g} s asked" + ("" if got >= 0.9 * asked else
                                    "; the take ended early and the trailing silence was trimmed (another seed, or trim=false to keep the silence)")})
        ctx.validation.extend(found)
        failed += sum(1 for check in found if check["status"] == "FAIL")
        transcript = [check["status"] for check in found if check["id"] == "AUDIO-ASR" and check["status"] != "NOT_TESTED"]
        if transcript:
            asr_checked += 1
            asr_failed += transcript[-1] == "FAIL"
        ctx.artifact(target, "audio", item["name"])
        first = first or target
        summary.append({"name": item["name"], "file": target.name, "kind": item.get("kind"), "text": item.get("text"),
                        "source": Path(used["path"]).name, "seed": used.get("seed"), "score": used.get("score"), "seconds": info.get("seconds"), "lufs": info.get("lufs"),
                        "true_peak": info.get("true_peak"), "gain_db": applied["gain_db"], "mode": applied["mode"],
                        "checks": {check["id"]: check["status"] for check in found},
                        "usable": not any(check["status"] == "FAIL" for check in found)})
    shutil.rmtree(work, ignore_errors=True)
    if first is None:
        raise RunFailed("no sound could be finished: " + "; ".join(f"{s['name']}: {s['error']}" for s in summary))
    ctx.asset.set_primary("audio", first)
    ctx.outputs["audio"] = first
    ctx.report("audio.json", {"format": fmt, "loudness": loudness, "true_peak": true_peak, "sample_rate": sample_rate,
                              "channels": channels, "items": summary})
    ctx.validation.append({"artifact": first.name, "id": "AUDIO-LISTEN", "status": "NOT_TESTED",
                           "detail": "checks measure levels, format and transcript or prompt match; nobody listened to the sound"})
    failed += len(lost)
    status = "WARNING" if failed else "PASS"
    made = len(summary) - len(lost)
    if asr_checked and asr_failed == asr_checked:
        # Every line failed its transcript: the files exist but none says its
        # line, so the job must not report success (a drone batch from Dia did).
        return {"status": "FAIL", "detail": f"every one of {asr_checked} line(s) failed its transcript check (AUDIO-ASR), "
                                            "so no file says its line; the files are kept for inspection. Try more takes, "
                                            "another seed, or engine=qwen3-tts with a voice description"}
    return {"status": status, "detail": f"{made} {fmt} file(s)" + (f"; not finished: {', '.join(lost)}" if lost else "")
            + (f"; {failed} failed check(s), see validation" if failed else "")}


MUSIC_KEY = re.compile(r"^[A-G](?:#|b)? (?:major|minor)$")


def _clap_scores(ctx: Context, items: list[dict], work: Path) -> dict[str, float] | None:
    """CLAP similarity for files made outside the sfx runtime (music). None
    when the check is off or the runtime is missing."""
    if not bool(ctx.params.get("check", True)) or not providers.get("audio-sfx", ctx.project).get("available"):
        return None
    try:
        result = audio.run_worker("sfx", {"job": "clap", "engine": "clap", "items": items}, work, timeout=1800)
    except audio.AudioError as exc:
        ctx.validation.append({"artifact": None, "id": "AUDIO-CLAP", "status": "NOT_TESTED", "detail": f"prompt match failed to run: {exc}"})
        return {}
    return {item["path"]: item["clap"] for item in result.get("items", [])}


def _measure_music(ffmpeg: str, path: Path, bpm: float) -> dict:
    """What a take plays: {"tempo": {"asked", "bpm", ...}, "tones": [...] or None}. A take that cannot be measured says why."""
    why = musiccheck.numpy_missing()
    if not why:
        try:
            samples, rate = musiccheck.read(ffmpeg, path)
            return {"tempo": {"asked": bpm, **musiccheck.tempo(samples, rate, bpm)}, "tones": musiccheck.steady_tones(samples, rate),
                    "tones_why": musiccheck.tones_unheard(samples, rate)}
        except audio.AudioError as exc:
            why = str(exc)
    return {"tempo": {"asked": bpm, "bpm": None, "pulses": [], "why": why}, "tones": None, "tones_why": why}


def _music_checks(name: str, take: dict, tolerance: float, loop: bool = False) -> list[dict]:
    tempo = take["tempo"]
    return [musiccheck.tempo_check(name, tempo, tempo["asked"], tolerance, loop),
            musiccheck.tones_check(name, take.get("tones"), take.get("tones_why") or tempo.get("why") or "")]


def _comfyforge_music(ctx: Context) -> dict:
    provider = _provider(ctx, "comfy-forge")
    root = Path(provider["path"])
    if not (root / "TOOLS" / "music.py").is_file():
        raise ProviderMissing(f"comfy-forge {provider.get('version') or ''} has no TOOLS/music.py; update comfy-forge to 0.8.0 or later")
    tags = str(ctx.params.get("tags") or "").strip()
    if not tags:
        raise RunFailed('describe the music with --set "tags=genre, mood, instruments, production"')
    lyrics_file = ctx.copied.get("lyrics")
    lyrics = str(ctx.params.get("lyrics") or "").strip()
    instrumental = bool(ctx.params.get("instrumental")) or (not lyrics and lyrics_file is None)
    try:
        seconds = float(ctx.params.get("seconds") or 60)
    except ValueError as exc:
        raise RunFailed("seconds must be a number") from exc
    # Upper limits belong to the model, and comfy-forge knows them: it refuses what its variant cannot make.
    if not 0 < seconds < float("inf"):
        raise RunFailed("seconds must be more than 0")
    bpm = int(ctx.params.get("bpm") or 120)
    if bpm < 1:
        raise RunFailed("bpm must be 1 or more")
    key = str(ctx.params.get("key") or "C major").strip()
    if not MUSIC_KEY.match(key):
        raise RunFailed("key must read like 'C major', 'F# minor' or 'Bb major'")
    takes = max(1, int(ctx.params.get("takes") or 2))
    tolerance = _num_param(ctx.params, "tempo_tolerance", musiccheck.TOLERANCE, 0, 100)
    loop, check = bool(ctx.params.get("loop")), bool(ctx.params.get("check", True))
    _notch_ready(ctx)
    try:
        variant = adapters.check_variant(root, "music", ctx.params.get("variant"))
    except adapters.AdapterError as exc:
        raise RunFailed(str(exc)) from exc
    name = audio._item_name(str(ctx.params.get("name") or "track"))
    work = _audio_work(ctx, "music")
    args = ["--tags", tags, "--duration", f"{seconds:g}", "--bpm", str(bpm), "--key", key,
            "--time-signature", str(ctx.params.get("time_signature") or "4"),
            "--language", str(ctx.params.get("language") or "en"),
            *(["--variant", variant] if variant else []), "--format", "flac"]
    if instrumental:
        args.append("--instrumental")
    elif lyrics_file is not None:
        args += ["--lyrics-file", str(lyrics_file)]
    else:
        args += ["--lyrics", lyrics]
    for param, flag in (("steps", "--steps"), ("cfg", "--cfg")):
        if str(ctx.params.get(param) or "").strip():
            args += [flag, str(ctx.params[param])]
    base_seed = int(ctx.params.get("seed") or 0)
    timeout = float(ctx.params.get("timeout") or 1800)
    takes_made: list[dict] = []
    try:
        with comfybackend.backend(root, str(ctx.params.get("backend") or "auto"), work / "comfyui.log",
                                  explicit=str(ctx.params.get("url") or "")) as (url, how):
            for k in range(takes):
                seed = base_seed + 17 * k + 1
                out = work / f"take{k + 1}"
                result = adapters.comfy_music(root, url, args + ["--seed", str(seed)], out, timeout=timeout)
                for path in result["files"]:
                    takes_made.append({"seed": seed, "path": str(path), "variant": result.get("variant")})
    except comfybackend.BackendError as exc:
        raise ProviderMissing(str(exc)) from exc
    except adapters.AdapterError as exc:
        raise RunFailed(str(exc)) from exc
    if not takes_made:
        raise RunFailed("comfy-forge reported success but wrote no audio")
    scores = _clap_scores(ctx, [{"name": name, "text": tags, "path": take["path"]} for take in takes_made], work / "clap")
    ffmpeg = providers.get("ffmpeg", ctx.project).get("path")
    for take in takes_made:
        take["clap"] = (scores or {}).get(take["path"])
        # Where the music stops: ACE-Step sometimes ends early and pads with silence.
        take["music_seconds"] = None
        if ffmpeg:
            try:
                level = audio.measure(ffmpeg, Path(take["path"]))
                tail = [start for start, end in level["silence"] if end is None or end >= seconds - 0.05]
                take["music_seconds"] = round(min(tail), 2) if tail else seconds
            except audio.AudioError:
                pass
            if check:
                take.update(_measure_music(ffmpeg, Path(take["path"]), bpm))
                take["checks"] = _music_checks(name, take, tolerance, loop)
        ctx.artifact(Path(take["path"]), "audio-take", f"takes/{Path(take['path']).parent.name}-{Path(take['path']).name}", save=False)
    ctx.asset.save()

    def rank(take: dict) -> tuple:
        full = take["music_seconds"] is None or take["music_seconds"] >= 0.9 * seconds
        # loop=true cuts whole bars of the tempo asked, which only fit a take that holds it.
        tempo = next((row["status"] for row in take.get("checks") or [] if row["id"] == "AUDIO-TEMPO"), "NOT_TESTED") if loop else ""
        return (full, {"PASS": 2, "WARNING": 0}.get(tempo, 1), take["clap"] if take["clap"] is not None else -1.0)

    # A take that fills the asked length wins over one that stops early; for a loop one that holds the tempo; CLAP decides among equals.
    best = max(takes_made, key=rank)
    entry = {"name": name, "source": Path(best["path"]), "text": tags, "kind": "music", "seed": best["seed"], "score": best["clap"],
             "requested_seconds": seconds, "checks": best.get("checks") or []}
    if loop:
        beats = int(str(ctx.params.get("time_signature") or "4"))
        entry["loop_bar"] = beats * 60.0 / bpm
    if best["clap"] is not None:
        entry["clap"] = _clap_check(name, best["clap"], len(takes_made), "match to the tags")
    elif scores is None:
        ctx.validation.append({"artifact": None, "id": "AUDIO-CLAP", "status": "NOT_TESTED",
                               "detail": "tag match off, or the sfx runtime (CLAP) is not installed"})
    entry["alternates"] = [
        dict({"path": t["path"], "seed": t["seed"], "score": t["clap"], "checks": t.get("checks") or []},
             **({"clap": _clap_check(name, t["clap"], len(takes_made), "match to the tags")} if t["clap"] is not None else {}))
        for t in sorted((t for t in takes_made if t is not best), key=rank, reverse=True)]
    if not instrumental:
        entry["lyrics"] = {"artifact": name, "id": "AUDIO-LYRICS", "status": "NOT_TESTED",
                           "detail": "sung words are not checked; speech recognition is unreliable on singing"}
    ctx.report("music-generation.json", {"backend": how, "tags": tags, "instrumental": instrumental, "seconds": seconds,
                                          "bpm": bpm, "key": key, "tempo_tolerance": tolerance, "best": best["path"],
                                          "takes": [{k: v for k, v in take.items() if k != "checks"} for take in takes_made]})
    ctx.outputs["audio_items"] = [entry]
    ctx.outputs["audio_kind"] = "music"
    return {"status": "PASS", "detail": f"{len(takes_made)} take(s) of {seconds:g} s through {how}"}


def _wav48(ctx: Context, ffmpeg: str, source: Path, target: Path) -> Path:
    """Any sound FFmpeg reads as the 48 kHz stereo WAV ACE-Step works on."""
    target.parent.mkdir(parents=True, exist_ok=True)
    done = run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(source), "-vn",
                "-af", ",".join(audio.mix_to(ffmpeg, source, 2)), "-ar", "48000", "-c:a", "pcm_f32le", str(target)], timeout=600)
    if done["returncode"] != 0 or not target.is_file():
        raise RunFailed(f"ffmpeg could not read {source.name}: {(done.get('stderr') or done.get('error') or '').strip()[-300:]}")
    return target


def _kept_check(ffmpeg: str, take: Path, source: Path, kept: list, fmt: str, loudness: str, true_peak: float, channels: int,
                work: Path) -> dict:
    """MUSIC-KEPT: outside the new music the finished sound is the source, sample for sample.

    Measured on the finished sound before a lossy encoder touches it: finished once more as 48 kHz WAV with the
    channels asked for."""
    proof = work / f"{take.stem}.kept.wav"
    try:
        applied = audio.finish(ffmpeg, take, proof, fmt="wav", loudness=loudness, true_peak=true_peak, sample_rate=48000, channels=channels,
                               work=work, seamless=True)
        worst = audio.kept_difference(ffmpeg, proof, source, kept, applied["gain_db"], channels)
    except audio.AudioError as exc:
        return {"id": "MUSIC-KEPT", "status": "FAIL", "detail": str(exc)}
    seconds = sum(end - first for first, end, _origin in kept) / 48000
    gain = applied["gain_db"]
    return {"id": "MUSIC-KEPT", "status": "PASS" if worst <= -80 else "FAIL",
            "detail": f"{seconds:.2f} s outside the new music " + ("are the source's own samples" if worst <= -80 else "should be the source's own samples")
                      + (f", the whole track turned {gain:+.2f} dB" if gain else "") + f" (largest difference {worst:.0f} dBFS"
                      + (")" if fmt in ("wav", "flac") else f", before {fmt} encoding)")}


def _loop_check(take: dict, bpm=None) -> dict:
    """MUSIC-LOOP: going from the last sample back to the first is no bigger a step than the music makes anyway."""
    step, near = take["seam_step"], take["near_step"]
    first, last = take["used"]
    cut = (f"; {take['bars']} whole bars" if take.get("bars") else
           f"; NOT cut to whole bars: less than 2 s of whole bars fit into it at {bpm:g} bpm, so the beat may skip" if bpm else
           "; not cut to whole bars, no bpm was given")
    return {"id": "MUSIC-LOOP", "status": "PASS" if step <= 1.5 * near + 1e-4 and (take.get("bars") or not bpm) else "WARNING",
            "detail": f"loops {last - first:g} s ({first:g} to {last:g} s of the source, without a quiet start or end"
                      + cut
                      + f"); the step from the last sample to the first is {step:g}, the largest other one within 0.1 s {near:g}"}


def _acestep_edit(ctx: Context) -> dict:
    ffmpeg = _provider(ctx, "ffmpeg")["path"]
    source = ctx.input("source")
    try:
        request = acestep.request_for(ctx.params)
        audio.check_finish(ctx.params)
        takes = max(1, int(ctx.params.get("takes") or 1))
        name = audio._item_name(str(ctx.params.get("name") or "").strip() or f"{source.stem}-{request['task']}")
        work = _audio_work(ctx, "acestep")
        reference = _wav48(ctx, ffmpeg, ctx.input("reference"), work / "reference.wav") if "reference" in ctx.copied else None
        seeds = [int(ctx.params.get("seed") or 0) + 17 * k + 1 for k in range(takes)]
        worked = _wav48(ctx, ffmpeg, source, work / "source.wav")
        request = acestep.fit(request, worked.stat().st_size / (48000 * 2 * 4))
        result = acestep.edit(request, worked, work, seeds,
                              str(ctx.params.get("model") or "").strip(), work, float(ctx.params.get("timeout") or 3600), reference)
    except (acestep.AceStepError, audio.AudioError) as exc:
        raise RunFailed(str(exc)) from exc
    made = result["items"]
    wanted = request["tags"] or f"solo {request['tracks'][0].replace('_', ' ')}"
    scores = _clap_scores(ctx, [{"name": name, "text": wanted, "path": take["path"]} for take in made], work / "clap")
    if scores is None:
        ctx.validation.append({"artifact": None, "id": "AUDIO-CLAP", "status": "NOT_TESTED",
                               "detail": "match to the tags off, or the sfx runtime (CLAP) is not installed"})
    rows = []
    for take in made:
        path = Path(take["path"])
        ctx.artifact(path, "audio-take", f"takes/{path.name}", save=False)
        score = (scores or {}).get(take["path"])
        rows.append({"path": take["path"], "seed": take["seed"], "score": score, "kept": take.get("kept") or [],
                     "checks": [_loop_check(take, request.get("bpm"))] if request["task"] == "loop" else [],
                     **({"clap": _clap_check(name, score, len(made), "match to the tags")} if score is not None else {})})
    ctx.asset.save()
    rows.sort(key=lambda row: (all(check["status"] == "PASS" for check in row["checks"]), row["score"] if row["score"] is not None else -1.0),
              reverse=True)
    best = rows[0]
    ctx.outputs["audio_items"] = [{**{k: v for k, v in best.items() if k != "path"}, "name": name, "source": Path(best["path"]), "text": wanted,
                                   "kind": "music", "worked": str(worked), "alternates": rows[1:],
                                   # Its ends are the source's own, or already shaped: no trim, no fade.
                                   "seamless": request["task"] in ("loop", "repaint", "extend"),
                                   **({"lyrics": {"artifact": name, "id": "AUDIO-LYRICS", "status": "NOT_TESTED",
                                                  "detail": "sung words are not checked; speech recognition is unreliable on singing"}}
                                      if request["lyrics"] else {})}]
    ctx.outputs["audio_kind"] = "music"
    ctx.report("music-edit.json", {"request": request, "best": best["path"], "takes": made,
                                   **{k: result.get(k) for k in ("gpu", "torch", "load_seconds", "vram_gb")}})
    return {"status": "PASS", "detail": f"{request['task']}: {len(made)} take(s) of {made[0]['seconds']:g} s with ACE-Step 1.5"}
