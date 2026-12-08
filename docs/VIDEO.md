# Video editing

`assetforge video` edits clips through FFmpeg. It needs no project, writes nothing but the output you name, and
prints one JSON object (size, fps, duration, exact frame count, codec, pixel format) for the result. Output is
H.264 yuv420p mp4 with `+faststart`: it plays in browsers, game engines and Media Foundation (Windows players,
Wallpaper Engine video textures), which shows H.264 High 4:4:4 as black.

Scope: this is *asset* video — loops, retimes, timecode and frames whose output is a texture or a game/wallpaper asset. Finishing a clip for viewers (captions, platform reframing/exports, loudness targets, shorts, HTML-to-MP4, downloading footage) is the sibling Video-Forge's job, not AssetForge's; see the 2026-12-05 sweep in `docs/UPSTREAM-EVALUATIONS.md` and `DECISIONS.md`.

| Command | Does |
|---|---|
| `video info SRC [--count-frames]` | Size, fps, duration, codec, pixel format, audio, `media_foundation_safe`; exact frame count with `--count-frames` |
| `video edit SRC OUT [--start S] [--end S] [--crop W:H:X:Y] [--scale WxH] [--fps N] [--speed X] [--reverse] [--boomerang] [--mute] [--crf N]` | Cut, crop, scale (`-2` keeps the aspect), speed, reverse, forward-then-back boomerang (2N-2 frames: neither end plays twice, so it loops seamlessly), frame rate. Speed, reverse and boomerang drop audio. `--crf` is 1-51 |
| `video loop SRC OUT [--fade S] [--start S] [--end S]` | Seamless loop: the tail crossfades into the head. Length = (end - start) - fade |
| `video retime SRC OUT --duration S [--fps N] [--no-smooth] [--not-looped]` | Exactly `duration` seconds as an exact frame count, motion-interpolated by default |
| `video timecode SRC OUT` | Stamps a timecode strip into the bottom 24 rows |
| `video timecode-read SRC [--frame N]` | Decodes the strip of one frame |
| `video frames SRC OUTDIR [--count N] [--crop ...] [--scale WxH] [--gray]` | N evenly spaced frames as `frame_000.png`... for a texture atlas |

Exit codes: 0 ok, 2 bad option value, 3 input missing, 4 FFmpeg missing, 6 FFmpeg failed or the input cannot be
used (its message is printed).

## Loops that stay seamless

`loop` keeps the clip's own motion across the seam: with a 1 s fade on a 8.6 s clip the jump from the last frame
to the first measured 1.13 (mean absolute gray difference), below the clip's own median frame-to-frame change of
1.23.

`retime` on a looped source reads the input twice, so the final interpolated frames blend back into the first frame.
Without that, FFmpeg's `minterpolate` drops the last interval: stretching a 7.6 s loop to 40 s with `-t 40` gave
1190 frames (39.67 s), not 1200. `retime` asks for the frame count and checks it.

## The timecode strip

A video plays on its own clock in many hosts (a shader, a game engine texture, a browser `<video>` drawn to a
canvas), so you cannot assume it started when your code did. `timecode` stamps each frame with its own position:

| Block (equal fifths of the width, bottom 24 rows) | Gray value |
|---|---|
| 1 black reference | 20 |
| 2 white reference | 235 |
| 3 coarse phase `p` (`frame / frames`) | `20 + 215 p` |
| 4 fine phase `frac(16 p)` | `20 + 215 frac(16 p)` |
| 5 finer phase `frac(256 p)` | `20 + 215 frac(256 p)` |

Read it by sampling the middle of each block and normalising blocks 3-5 by the two references (this cancels
limited/full range differences) to `c`, `f`, `g`. Then refine the fine phase with the finer one,
`f' = (floor(16 f - g + 0.5) + g) / 16`, and `p = frac((floor(16 c - f' + 0.5) + f') / 16)`. In a shader that is a
handful of texture reads; `timecode-read` does the same from a file. Two code blocks alone resolve only 1/3440 of
the clip, so longer clips decoded some frames as their neighbour; the third block keeps every frame exact up to
18,000 frames (10 minutes at 30 fps) even with a code value of compression noise, and `timecode` refuses a longer
clip. Keep the strip out of what you show (crop it, or window your sampling above it).

Versions 0.10-0.17 stamped four blocks in quarters (no finer block). `timecode-read` still reads those clips and
reports `layout: 4`; a shader written for quarters must move to fifths and add the finer block, or keep reading
clips stamped by the older version. Restamp a four-block clip whose last frames read wrong: in its final ~1.4% the
coarse block is within three codes of white, and the reader takes it for the five-block layout.

## Recipes for common jobs

```
assetforge video loop clip.mp4 loop.mp4 --fade 1                       # seamless loop
assetforge video edit loop.mp4 sub.mp4 --crop 560:760:80:250            # crop to the subject
assetforge video retime loop.mp4 slow40.mp4 --duration 40               # 40 s, 1200 frames, smooth
assetforge video timecode slow40.mp4 slow40_tc.mp4                      # frame-accurate sync for a shader
assetforge video frames loop.mp4 atlas_frames --count 64 --gray --scale 256x512
assetforge video edit clip.mp4 boom.mp4 --start 2 --end 4 --boomerang   # ping-pong loop
```
