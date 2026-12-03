"""Video editing through FFmpeg: inspect, cut/crop/scale/speed, seamless loops, exact-length retimes with motion
interpolation, a machine-readable timecode strip, and frame extraction.

Every function takes the ffmpeg path (the `ffmpeg` provider) and returns a JSON-able dict. Outputs are H.264
yuv420p mp4 with +faststart unless the caller asks otherwise: that plays everywhere, including Media Foundation
(Wallpaper Engine video textures, Windows players), which shows H.264 High 4:4:4 as black. 4:2:0 needs an even
width and height, so every encode ends by cropping at most one column and one row (the right and bottom edge).
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path

ENCODE = ["-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
# libx264 refuses to open yuv420p at an odd size. A crop anchored at 0:0 drops the last column/row and resamples
# nothing, so an even source passes through untouched.
EVEN = "crop=trunc(iw/2)*2:trunc(ih/2)*2:0:0"
TC_ROWS = 24          # timecode strip height in pixels (even, for 4:2:0 chroma)
TC_BLACK, TC_WHITE = 20, 235


class VideoError(RuntimeError):
    pass


def ffprobe_for(ffmpeg: str) -> str:
    sibling = Path(ffmpeg).with_name("ffprobe.exe" if ffmpeg.lower().endswith(".exe") else "ffprobe")
    found = str(sibling) if sibling.is_file() else shutil.which("ffprobe")
    if not found:
        raise VideoError("ffprobe not found next to ffmpeg or on PATH")
    return found


def _run(cmd: list[str], timeout: float = 3600) -> str:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        raise VideoError(f"{Path(cmd[0]).name} did not finish within {timeout:g} s") from None
    except OSError as exc:
        raise VideoError(f"cannot run {cmd[0]}: {exc}") from None
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip()[-400:] or f"exit code {proc.returncode}, no message"
        raise VideoError(f"{Path(cmd[0]).name} failed: {tail}")
    return proc.stdout


def _duration(meta: dict) -> float:
    """The container duration, or a VideoError that says how to get one (a raw .h264 stream has none)."""
    if not meta.get("duration") or meta["duration"] <= 0:
        raise VideoError(f"{meta['path']}: no duration in the container; remux first: "
                         "ffmpeg -i in.h264 -c copy out.mp4")
    return float(meta["duration"])


def _number(value) -> float:
    """ffprobe prints a number, "N/A" or nothing; anything but a number is 0.0 (unknown)."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def info(ffmpeg: str, src: Path, count_frames: bool = False) -> dict:
    """Size, frame rate, duration, codec, pixel format, audio; exact frame count when asked (decodes the file)."""
    args = [ffprobe_for(ffmpeg), "-v", "error"] + (["-count_frames"] if count_frames else []) + [
        "-show_entries", "stream=codec_type,codec_name,pix_fmt,width,height,r_frame_rate,nb_frames,nb_read_frames:"
        "format=duration,size", "-of", "json", str(src)]
    data = json.loads(_run(args, timeout=600) or "{}")
    streams = data.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not v:
        raise VideoError(f"no video stream in {src}")
    fps = Fraction(v.get("r_frame_rate") or "0/1")
    frames = v.get("nb_read_frames") if count_frames else v.get("nb_frames")
    return {
        "path": str(src), "width": int(v["width"]), "height": int(v["height"]),
        "fps": round(float(fps), 6) if fps else None, "fps_exact": str(fps),
        "duration": _number(data.get("format", {}).get("duration")),
        "frames": int(frames) if frames not in (None, "N/A") else None,
        "codec": v.get("codec_name"), "pix_fmt": v.get("pix_fmt"),
        "audio": any(s.get("codec_type") == "audio" for s in streams),
        "bytes": int(data.get("format", {}).get("size") or 0),
        "media_foundation_safe": v.get("codec_name") == "h264" and v.get("pix_fmt") == "yuv420p",
    }


def _encode_args(crf: int, mute: bool) -> list[str]:
    return ENCODE + ["-crf", str(crf), "-preset", "medium"] + (["-an"] if mute else ["-c:a", "aac", "-b:a", "160k"])


def _finish(ffmpeg: str, out: Path, extra: dict) -> dict:
    r = info(ffmpeg, out, count_frames=True)
    r.update(extra)
    return r


def edit(ffmpeg: str, src: Path, out: Path, start: float | None = None, end: float | None = None,
         crop: str | None = None, scale: str | None = None, fps: float | None = None, speed: float = 1.0,
         reverse: bool = False, boomerang: bool = False, mute: bool = False, crf: int = 18) -> dict:
    """Cut, crop (W:H:X:Y), scale (WxH, -2 keeps aspect), change speed, reverse, boomerang (forward then back,
    loops seamlessly), set the frame rate. Speed or reverse drops audio."""
    if speed <= 0:
        raise VideoError("speed must be > 0")
    vf = []
    if crop:
        vf.append("crop=" + crop)
    if scale:
        vf.append("scale=" + scale.lower().replace("x", ":") + ":flags=lanczos")
    if speed != 1.0:
        vf.append(f"setpts=PTS/{speed}")
    if fps:
        vf.append(f"fps={fps}")
    vf.append(EVEN)
    drop_audio = mute or speed != 1.0 or reverse or boomerang
    cmd = [ffmpeg, "-v", "error", "-y"]
    if start is not None:
        cmd += ["-ss", str(start)]
    if end is not None:
        cmd += ["-to", str(end)]
    cmd += ["-i", str(src)]
    chain = ",".join(vf) or "null"
    if boomerang:
        # the reversed half skips its first frame (the forward half's last), so the turn does not stall
        cmd += ["-filter_complex", f"[0:v]{chain},split[f][b];[b]reverse,trim=start_frame=1,setpts=PTS-STARTPTS[r];"
                                   f"[f][r]concat=n=2:v=1:a=0[v]", "-map", "[v]"]
    elif reverse:
        cmd += ["-vf", chain + ",reverse"]
    elif vf:
        cmd += ["-vf", chain]
    cmd += _encode_args(crf, drop_audio) + [str(out)]
    out.parent.mkdir(parents=True, exist_ok=True)
    _run(cmd)
    return _finish(ffmpeg, out, {"op": "edit", "audio_dropped": drop_audio and not mute})


def loop(ffmpeg: str, src: Path, out: Path, fade: float = 1.0, start: float = 0.0, end: float | None = None,
         crf: int = 18) -> dict:
    """Seamless loop by crossfading the tail into the head. Output length = (end - start) - fade; its last frame
    flows into its first. Audio is dropped."""
    src_info = info(ffmpeg, src)
    end = _duration(src_info) if end is None else end
    length = end - start - fade
    if fade <= 0 or length <= fade:
        raise VideoError(f"need end - start > 2 x fade (got {end - start:.3f} s for fade {fade} s)")
    fc = (f"[0:v]trim={start}:{start + length},setpts=PTS-STARTPTS[a];"
          f"[0:v]trim={start + length}:{start + length + fade},setpts=PTS-STARTPTS[b];"
          f"[b][a]xfade=transition=fade:duration={fade}:offset=0,{EVEN},format=yuv420p[v]")
    out.parent.mkdir(parents=True, exist_ok=True)
    _run([ffmpeg, "-v", "error", "-y", "-i", str(src), "-filter_complex", fc, "-map", "[v]"]
         + _encode_args(crf, True) + [str(out)])
    return _finish(ffmpeg, out, {"op": "loop", "fade": fade, "loop_length": round(length, 6)})


def retime(ffmpeg: str, src: Path, out: Path, duration: float, fps: float = 30.0, smooth: bool = True,
           looped: bool = True, crf: int = 18) -> dict:
    """Stretch or squeeze to exactly `duration` seconds at `fps`, as an exact frame count. `smooth` uses motion
    interpolation (minterpolate) instead of repeating frames. `looped` treats the source as a seamless loop: the
    input is read twice so the last interpolated frames blend back into the first (minterpolate drops the final
    interval otherwise: a 7.6 s clip stretched to 40 s with -t gave 1190 frames, 39.67 s)."""
    src_info = info(ffmpeg, src)
    if duration <= 0 or fps <= 0:
        raise VideoError("duration and fps must be > 0")
    frames = round(duration * fps)
    factor = duration / _duration(src_info)
    motion = (f"minterpolate=fps={fps}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1" if smooth else f"fps={fps}")
    cmd = [ffmpeg, "-v", "error", "-y"] + (["-stream_loop", "1"] if looped else []) + [
        "-i", str(src), "-an", "-vf", f"setpts=PTS*{factor},{motion},{EVEN},format=yuv420p", "-frames:v", str(frames)]
    out.parent.mkdir(parents=True, exist_ok=True)
    _run(cmd + _encode_args(crf, True) + [str(out)], timeout=6 * 3600)
    r = _finish(ffmpeg, out, {"op": "retime", "target_frames": frames, "smooth": smooth, "looped": looped})
    if r["frames"] != frames:
        raise VideoError(f"retime wrote {r['frames']} frames, expected {frames}")
    return r


def _tc_levels(p: float) -> tuple[int, int]:
    return round(TC_BLACK + (TC_WHITE - TC_BLACK) * p), round(TC_BLACK + (TC_WHITE - TC_BLACK) * ((p * 16.0) % 1.0))


def _kill(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        try:
            proc.kill()
        except OSError:
            pass


def _wait(proc: subprocess.Popen, timeout: float) -> int | None:
    """Exit code, or None when the process had to be killed after `timeout` seconds."""
    try:
        return proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill(proc)
        proc.wait()
        return None


def _tail(handle, code: int | None) -> str:
    handle.seek(0)
    text = handle.read().decode("utf-8", "replace").strip()[-400:]
    if text:
        return text
    return "did not finish in time" if code is None else f"exit code {code}, no message"


def timecode_stamp(ffmpeg: str, src: Path, out: Path, crf: int = 17) -> dict:
    """Paint a timecode strip over the bottom TC_ROWS rows of every frame. Four equal flat blocks: black ref (20),
    white ref (235), coarse phase p, fine phase frac(16 p), where p = frame / frames. A shader or script reads the
    strip, normalises by the two refs (so the decoder's colour range does not matter) and gets the exact frame
    the player is showing: see `timecode_decode`."""
    meta = info(ffmpeg, src, count_frames=True)
    # The decoder crops to an even size (see EVEN), so the strip is painted on the frame that is encoded.
    w, h, n_total = meta["width"] - meta["width"] % 2, meta["height"] - meta["height"] % 2, meta["frames"]
    if not n_total or h < TC_ROWS * 4 or w < 16:
        raise VideoError("video too small or frame count unknown")
    q = w // 4
    blocks = [(0, q), (q, 2 * q), (2 * q, 3 * q), (3 * q, w)]
    out.parent.mkdir(parents=True, exist_ok=True)
    size, row = w * h * 3, w * 3
    n = 0
    # stderr goes to temp files: an undrained stderr pipe can block either process just like stdout.
    with tempfile.TemporaryFile() as dec_err, tempfile.TemporaryFile() as enc_err:
        try:
            dec = subprocess.Popen([ffmpeg, "-v", "error", "-i", str(src), "-vf", EVEN, "-f", "rawvideo",
                                    "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE, stderr=dec_err)
        except OSError as exc:
            raise VideoError(f"cannot run {ffmpeg}: {exc}") from None
        try:
            enc = subprocess.Popen([ffmpeg, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
                                    "-r", meta["fps_exact"], "-i", "-", "-g", "30"] + _encode_args(crf, True) + [str(out)],
                                   stdin=subprocess.PIPE, stderr=enc_err)
        except OSError as exc:
            dec.kill()
            dec.wait()
            dec.stdout.close()
            raise VideoError(f"cannot run {ffmpeg}: {exc}") from None
        finished = broken = False
        try:
            while True:
                buf = dec.stdout.read(size)
                if len(buf) < size:
                    finished = True
                    break
                f = bytearray(buf)
                coarse, fine = _tc_levels(n / n_total)
                for (x0, x1), v in zip(blocks, (TC_BLACK, TC_WHITE, coarse, fine)):
                    fill = bytes([v]) * ((x1 - x0) * 3)
                    for y in range(h - TC_ROWS, h):
                        f[y * row + x0 * 3:y * row + x1 * 3] = fill
                try:
                    enc.stdin.write(f)
                except OSError:  # BrokenPipeError, or EINVAL on Windows: the encoder has gone
                    broken = True
                    break
                n += 1
        finally:
            # Stop the decoder before waiting on anything: when the encoder died, the decoder is blocked writing a
            # frame into a pipe that nobody reads any more, and waiting on it would hang for ever.
            if not finished:
                _kill(dec)
                if not broken:  # interrupted (Ctrl+C or an error above): do not leave the encoder running either
                    _kill(enc)
            dec.stdout.close()
            try:
                enc.stdin.close()
            except OSError:
                pass
            enc_rc = _wait(enc, 3600)
            dec_rc = _wait(dec, 60)
        if enc_rc != 0:
            raise VideoError("encode failed: " + _tail(enc_err, enc_rc))
        if broken:
            raise VideoError("encode failed: the encoder stopped reading frames: " + _tail(enc_err, enc_rc))
        if dec_rc != 0:
            raise VideoError(f"decode of {src} failed: " + _tail(dec_err, dec_rc))
    return _finish(ffmpeg, out, {"op": "timecode", "stamped_frames": n, "strip_rows": TC_ROWS,
                                 "blocks": ["black ref", "white ref", "coarse p", "fine frac(16p)"]})


def timecode_decode(black: float, white: float, coarse: float, fine: float) -> float:
    """Phase 0..1 from the four block values (any common scale). Same maths as the shader side."""
    span = max(white - black, 1e-6)
    c = min(max((coarse - black) / span, 0.0), 1.0)
    f = min(max((fine - black) / span, 0.0), 1.0)
    import math
    return ((math.floor(c * 16.0 - f + 0.5) + f) / 16.0) % 1.0


def timecode_read(ffmpeg: str, src: Path, frame: int) -> dict:
    """Decode the strip of one frame of a stamped video."""
    meta = info(ffmpeg, src, count_frames=True)
    w, h = meta["width"], meta["height"]
    cmd = [ffmpeg, "-v", "error", "-i", str(src), "-vf", f"select=eq(n\\,{int(frame)})",
           "-fps_mode", "passthrough", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=600)
    except subprocess.TimeoutExpired:
        raise VideoError(f"reading frame {frame} of {src} did not finish within 600 s") from None
    except OSError as exc:
        raise VideoError(f"cannot run {ffmpeg}: {exc}") from None
    if proc.returncode != 0:
        tail = proc.stderr.decode("utf-8", "replace").strip()[-400:] or f"exit code {proc.returncode}, no message"
        raise VideoError(f"ffmpeg failed: {tail}")
    raw = proc.stdout
    if len(raw) < w * h:
        raise VideoError(f"frame {frame} not found")
    q = w // 4
    y0, y1 = h - TC_ROWS + 6, h - 6
    vals = []
    for k in range(4):
        xs = range(k * q + q // 4, k * q + 3 * q // 4)
        tot = sum(raw[y * w + x] for y in range(y0, y1) for x in xs)
        vals.append(tot / ((y1 - y0) * len(xs)))
    phase = timecode_decode(*vals)
    return {"frame": frame, "frames": meta["frames"], "phase": round(phase, 6), "decoded_frame": round(phase * meta["frames"], 2),
            "expected_phase": round(frame / meta["frames"], 6), "blocks": [round(v, 1) for v in vals]}


def frames(ffmpeg: str, src: Path, outdir: Path, count: int, crop: str | None = None, scale: str | None = None,
           gray: bool = False) -> dict:
    """`count` frames spread evenly over the clip as PNGs (frame_001.png ...), e.g. for a texture atlas. Frames an
    earlier run left in `outdir` (frame_*.png only) are removed first, so the folder and the count match this run."""
    meta = info(ffmpeg, src)
    if count < 1:
        raise VideoError("count must be >= 1")
    vf = [f"fps={count}/{_duration(meta)}"]
    if crop:
        vf.append("crop=" + crop)
    if scale:
        vf.append("scale=" + scale.lower().replace("x", ":") + ":flags=lanczos")
    if gray:
        vf.append("format=gray")
    outdir.mkdir(parents=True, exist_ok=True)
    for stale in outdir.glob("frame_*.png"):
        try:
            stale.unlink()
        except OSError as exc:
            raise VideoError(f"cannot remove {stale} left by an earlier run: {exc}") from None
    _run([ffmpeg, "-v", "error", "-y", "-i", str(src), "-vf", ",".join(vf), "-frames:v", str(count),
          str(outdir / "frame_%03d.png")])
    written = sorted(outdir.glob("frame_*.png"))
    return {"op": "frames", "folder": str(outdir), "count": len(written), "requested": count,
            "first": str(written[0]) if written else None}
