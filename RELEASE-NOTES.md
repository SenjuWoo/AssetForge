# AssetForge 0.10.0 — video and audio clip editing, image finishing

AssetForge edits finished video and audio clips without a project, gives a picture one finishing pass, and no longer reports a voice batch as a success when none of its lines is spoken.

## New

- `assetforge video`:
  - `info`, `edit`, `loop`, `retime`, `timecode`, `timecode-read` and `frames`, all through FFmpeg.
  - `edit` cuts, crops, scales, changes speed, reverses, boomerangs and sets the frame rate.
  - `loop` makes a seamless loop.
  - `retime` stretches a loop to an exact length and frame count with motion interpolation.
  - `timecode` stamps a strip that a shader or script can read to tell which frame is showing.
  - `frames` pulls evenly spaced frames for a texture atlas.
  - Output is H.264 yuv420p.
- `assetforge audio`:
  - `info` and `fade`.
  - `trim` starts a hit just before its transient.
  - `loop` makes a seamless loop with an equal-power crossfade of the tail into the head.
  - `muffle` has sand, wall and underwater presets.
- Recipe `image-finish`: one unsharp mask and a tone curve over a picture made from mixed sources, with alpha kept. `docs/IMAGE-FINISHING.md` shows the same pass in GIMP and some repair techniques.

## Fixed

- A voice batch in which every line fails its Whisper transcript check now fails the job. Before, a model could produce drones and the job still reported success.
- Every finished line now has a `usable` flag.
- When Whisper hears the same phrase over and over, AUDIO-ASR reports it as a take with no speech.

## Verified

Windows 11, FFmpeg 9.1, Python 3.14:

- `video`: on a real 720x1280 clip, the jump at the loop seam was smaller than the clip's own frame-to-frame change. A 300-frame retime came out exact, and the timecode read back within 0.02 frame.
- `audio`: a hit with 0.5 s of silence before it was trimmed to start 40 ms before its onset. An 8 s bed looped with a 2 s crossfade came out at exactly 6 s, with no jump at the seam.
- `image-finish` kept the picture's size and alpha.
- The full local suite passes.

## Not verified

- Nobody judged the muffle presets by ear, or the finishing pass by eye.
