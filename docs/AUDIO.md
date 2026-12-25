# Audio

AssetForge makes voice lines, sound effects and music with local open-weight models, then trims, levels, encodes and measures them. It can also finish audio you already have. Nothing is sent to a hosted service.

| Recipe | What it makes | Engine |
| --- | --- | --- |
| `audio-voice` | Voice lines from text, one line or a whole lines file | Qwen3-TTS (default), Dia, Kokoro |
| `audio-sfx` | Sound effects from text prompts | MOSS-SoundEffect v2 |
| `audio-music` | Songs and instrumentals from style tags, with optional lyrics | comfy-forge's music model (ACE-Step 1.5 or later) |
| `audio-music-edit` | An existing track changed: a stretch made anew, extended, closed into a loop, covered, an instrument taken out or added | ACE-Step 1.5 |
| `audio-process` | Trimmed, levelled, converted copies of existing audio | FFmpeg only |

`export --target minecraft` packages finished sounds for a resource pack or mod, with a `sounds.json`. The `godot`, `roblox` and `generic` targets also take audio.

## Setup

```bat
assetforge.cmd audio-setup            :: all three runtimes
assetforge.cmd audio-setup speech     :: or one: speech, sfx, kokoro
assetforge.cmd audio-setup music-edit :: for audio-music-edit only (about 12 GB)
assetforge.cmd audio-setup --list     :: what is installed and its size on disk; changes nothing
assetforge.cmd audio-setup --link     :: turn identical files into hardlinks to one copy; downloads nothing
```

`audio-setup` uses [uv](https://docs.astral.sh/uv/) to build one isolated Python environment per runtime under `~/.assetforge/audio/envs/` (or the folder in `ASSETFORGE_AUDIO_HOME`). It uses the Python AssetForge itself runs on and does not download another one. It installs the exact package set that was proven together (`src/assetforge/data/audio/*.txt` on Windows) and PyTorch from the PyTorch index (CUDA when `nvidia-smi` works, otherwise CPU; force it with `--device`). Then it runs a smoke test in each runtime, and only a runtime that passes counts as installed.

The three runtimes pin the same PyTorch and CUDA wheels, about 4.4 GB each, and share one copy on disk. uv installs a package by hardlinking it from its cache. AssetForge runs uv with `UV_LINK_MODE=hardlink`, and when uv's cache is on another volume than the audio home, where hardlinks are impossible and uv would copy, it gives uv a cache inside the audio home (`uv-cache`). After setup, any identical runtime files that are still separate copies are linked.

`audio-setup --link` does that for an existing install in place: byte-identical files of 64 KB or more in the runtimes and the model cache become hardlinks to one copy. Nothing is reinstalled or downloaded. uv, pip and the Hugging Face hub replace a file rather than write into it, so updating one runtime never changes another. `--list` shows both numbers: the size on disk, and the larger total that a tool adding up every file reports when it counts each hardlink again.

Model weights download on first use into `~/.assetforge/audio/hf`. Once a runtime's models are cached, its jobs run with `HF_HUB_OFFLINE=1` and use the cached revision. Without that, a model repository that moves `main`, even for a README edit, makes the next run download its whole snapshot again beside the old one (11 GB for MOSS-SoundEffect). A file the cache lacks, such as a Kokoro voice not used before, is fetched by one online retry. Set `HF_HUB_OFFLINE=0` yourself to pick up new model revisions. Expect about 4 GB per Qwen3-TTS model, 3 GB for Dia, 1.6 GB for Whisper, 5 GB for MOSS-SoundEffect v2 and its text encoder, and 0.3 GB for Kokoro.

The home sits outside `AppData` on purpose. Sandboxed hosts, such as an MSIX-packaged desktop app, redirect writes to `AppData`, and a runtime written there would be invisible to every other shell.

| Runtime | Engines | Models | Licences |
| --- | --- | --- | --- |
| `speech` | `qwen3-tts`, `dia`, Whisper check | Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign and -Base, nari-labs/Dia-1.6B-0626, openai/whisper-large-v3-turbo | Apache-2.0, Apache-2.0, MIT |
| `sfx` | `moss-sfx`, CLAP check | OpenMOSS-Team/MOSS-SoundEffect-v2.0, laion/larger_clap_general | Apache-2.0 |
| `kokoro` | `kokoro` | hexgrad/Kokoro-82M | Apache-2.0 |

All the model weights above allow commercial use. Clone only voices you have the rights to.

## Voice lines

```bat
assetforge.cmd run audio-voice --input lines=princess.txt --set "voice=A young woman with a warm, bright, slightly haughty voice, like a pampered village princess."
assetforge.cmd run audio-voice --set engine=dia --input lines=grunts.txt --input reference=princess-reference.wav --set "ref_text=Hello there. This is how I sound..."
assetforge.cmd run audio-voice --set engine=kokoro --set "text=Welcome to my village." --set name=welcome
```

A lines file is a text file with one `name: text` line per sound. A JSON object (`{"greet1": "Hello."}`) or a JSON list also works, and plain lines are numbered. Names become file names.

- **`qwen3-tts`** (default). Describe the voice in `voice`. AssetForge designs a reference voice from that description, auditions a few seeds, keeps the one Whisper hears most clearly, and then clones that reference for every line. A whole set of lines keeps one voice. To clone a recording you have instead, pass `--input reference=<wav>` with `ref_text` set to its exact words. Ten languages are supported (`language`).
- **`dia`**. Use it for nonverbal sounds written in parentheses: `(laughs)`, `(gasps)`, `(sighs)`, `(screams)`, `(coughs)`. It takes a reference the same way, so a voice designed by Qwen3-TTS can carry over (the `reference.wav` in the voice asset's `work/voice/` folder). Dia's takes vary more than Qwen3-TTS's, so give it more takes.
- **`kokoro`**. Use it for fast preset voices such as `af_heart`, `af_bella`, `bf_emma` and `am_adam`. The first letter of the voice name sets the accent (`a` American, `b` British). It runs on a CPU, so it fits quick placeholders and narration.

Each line gets `takes` attempts (default 3; 1 for Kokoro). Whisper transcribes every take, and the take whose words match the text best wins. Length, dead air, clipping and pitch distance from the reference break ties. All takes stay in the asset as `audio-take` artifacts, so you can pick a different one.

## Sound effects

```bat
assetforge.cmd run audio-sfx --set "prompt=A heavy wooden door creaking open slowly in a stone hall" --set name=door --set seconds=3
assetforge.cmd run audio-sfx --input prompts=sfx.txt --set takes=4
```

Describe the sound the way a caption would: the source, the action, the space, and how long it lasts. Short one-off sounds (a footstep, a click, a hit) work best as one short clause with a matching length and more takes: `prompt=a single footstep on grass`, `seconds=1`, `takes=6` passed every check where `one soft bare footstep on grass, close, short` at 2 s and 3 takes scored CLAP 0.17–0.22 and made several steps per take. MOSS-SoundEffect v2 writes 48 kHz audio up to 30 seconds long. It always denoises a full 30-second window and then crops it, so a take costs the same whatever its length: about 17 seconds at 100 steps on an RTX 4080 SUPER. The model needs about 10.5 GB of GPU memory; the whole worker, with CLAP, has been seen to hold up to 14.4 GB. `steps` (default 100) trades speed for detail, and `cfg` (default 4.0) controls how closely it follows the prompt. CLAP judges every take (see below), and the best is kept. A take with no sound in it (loudest sample under -40 dBFS) loses to any take that has sound, whatever its score. CLAP scores the whole clip, so a take where the model filled the window with a second hit after the main sound faded can still win: `AUDIO-TAIL` warns about it, and `--set tail=trim` ends a one-shot at the quiet point before that hit with an 80 ms fade (leave `warn` for sounds meant to repeat, such as footsteps). If the kept take still cannot be finished, the next one is used (`AUDIO-TAKE`); an item with no usable take fails alone (`AUDIO-FINISH`) and the others are finished. `audio-process --input source=<asset>/outputs/audio-generation.json` finishes the existing takes again without generating.

**What counts as the right sound.** The match with a long prompt is a poor judge by itself: two clicks can pass as a breaking beam while a correct soft whinny fails. So every take is also scored against one fixed list of plain kinds of sound (`src/assetforge/soundkind.py`: metal hit, wood break, thud, cloth, whoosh, hoof and so on, with speech, music, tone, engine, glass and gun among them). The kind is read from the prompt, and a take passes when that kind is among the first three. A prompt can name several kinds ("a sword hits a shield and the crowd cheers"): then all of them must be heard, else the prompt match decides. Two kinds cannot both be first, so each further kind widens the places by one (two kinds: the first four). When none is heard, a take that would pass is a WARNING. When one take has the kind at a low prompt match and another passes the prompt match without the kind, the result is a WARNING that names both: listen to them. The one with the kind is kept, unless its prompt match alone is a FAIL and the other is not just clicks or a boom. Under a prompt match of 0.10 (`match_floor`) no place in the list makes a take pass. What a prompt rules out ("no music", "without voices") is not asked for. When no kind can be read from the prompt, the prompt match decides as before. Words can be misread, so the check says which kind it took. Say it yourself with `--set "kind=wood_break"`, with your own words (`--set "kind=ice cracking"`), or per entry in a JSON prompts file (`{"name": "crack", "prompt": "...", "kind": "wood_break"}`); `kind=off` goes back to the prompt match. With a kind you named, hearing one of them is enough, and a take where it is not among the first three is one step worse than its prompt match, down to FAIL.

- For a break (wood, glass, cloth), alone or beside other sounds, two numbers are measured as well: the seconds within 20 dB of the peak, which a click hardly has, and the share of energy above 200 Hz, which a bass boom lacks. Below 0.10 s or 30 % is a WARNING. The limits are low on purpose: ask for `break_seconds=0.35` when a big beam should come apart. For impacts the numbers are only reported.
- **Wording.** "sharp crack", "splintering" and "snaps" give a break; "deep crack" and "deep impact" come back as a bass boom.
- `audio-generation.json` keeps for every take the kind, its rank, the five nearest kinds, both measurements and the limits. Every limit is a param ([RECIPES.md](RECIPES.md#audio-sfx)).
- The list, the rank and the limits come from one game's takes and were not calibrated by listening: the verdict says what CLAP ranks, not that the sound is good.

**Planning.** On a 16 GB RTX 4080 SUPER one project measured about 75 s of model loading per job, then 20 to 55 s per take of 3 to 8 s; 346 takes in 25 jobs took 2.8 hours. One job with many prompts loads the model once.

## Music

```bat
assetforge.cmd run audio-music --set "tags=medieval village tavern music, lute, wooden flute, light hand drums, cheerful" --set seconds=60 --set bpm=100 --set "key=D major" --set name=tavern
assetforge.cmd run audio-music --input song.txt --set "tags=medieval folk song, female vocals, lute, tambourine, upbeat" --set seconds=90
```

Music comes from [comfy-forge](https://github.com/SenjuWoo/comfy-forge) 0.8.0 or later. It owns the music models and their ComfyUI; install the weights there with `TOOLS\Install-MusicModels.ps1 -Set aio`. AssetForge sends the job, keeps every take, scores each against the tags with CLAP (when the `sfx` runtime is installed), and finishes the best one to -16 LUFS stereo at 48 kHz.

- **Backend.** By default AssetForge uses a ComfyUI that is already running (SwarmUI's backend counts). If none is, it starts comfy-forge's ComfyUI headless on a free local port for the job and stops it afterwards. Startup took 18 s in testing. `--set backend=running` refuses to start one.
- **Lyrics.** Use a lyrics file or `--set lyrics=...` with `[Verse]` and `[Chorus]` tags. With no lyrics, the track is instrumental. The sung words are not checked (`AUDIO-LYRICS NOT_TESTED`): speech recognition is unreliable on singing.
- **Length.** ACE-Step sometimes ends a song before the asked length and fills the rest with silence. Takes that fill the length are preferred, and `AUDIO-LENGTH` warns when the kept take is under 90% of the request. Run more takes, or pass `trim=false` to keep the silence.
- **Loops.** `--set loop=true` turns the track into a seamless loop for game music, using `bpm` and `time_signature` to find the bars. The loop runs from the first to the last bar at full level, so a quiet intro or a fading outro is left out. Its last bar is crossfaded into its first, so playback wraps without a gap or a click. `AUDIO-LOOP` reports which bars were kept, and warns when quiet bars sit inside the loop. The loop needs at least 4 full bars.
- **Tempo.** The model treats `bpm` as a wish: of 25 takes from one project several were 1 to 6 % off, most of them steady at a tempo of their own. `AUDIO-TEMPO` measures every take, and `music-generation.json` holds the pulses found beside the `asked` one. It says "unknown" when no pulse stands out, and names the candidates when half or double tempo is as likely, or when the accents fit another tempo on the same grid as well (90 or 135 in triplets). When they fit it better it is a WARNING: every third eighth note of a 140 bpm track is a steady 93.3 bpm too. With `loop=true` a take that holds the tempo is preferred, because the loop is cut to bars of the tempo asked. Ask for 3 to 4 takes per piece and pick.
- **Metre.** `time_signature` is a wish too: four of those takes played in three although four was asked. AssetForge does not measure it. Count along before you cut a loop or lay stems over each other.
- **Thin tones.** The model can leave steady narrow tones in the top octave, a faint whistle in quiet passages. `AUDIO-TONES` finds them from 9 to 20 kHz in each take. `--set notch=true` removes the ones it found, before finishing, and measures again; `audio-process` has the same param for a file you already have. One near 13.2 kHz comes back in several takes, the others differ, so no frequency is built in.
- **Speed.** On an RTX 4080 SUPER with the `aio` variant, a 40 s song took about 15 s per take through a running backend. A job of 3 takes that also starts the backend took 100 to 170 s and about 9 GB of GPU memory.

### Changing a track

```bat
assetforge.cmd run audio-music-edit --input tavern.ogg --set task=loop --set "tags=medieval tavern folk, lute, wooden flute, hand drums"
assetforge.cmd run audio-music-edit --input tavern.ogg --set start=15 --set end=22 --set "tags=medieval tavern folk, fiddle solo"
assetforge.cmd run audio-music-edit --input tavern.ogg --set task=extend --set seconds=20 --set "tags=medieval tavern folk, lute, wooden flute"
```

`audio-music-edit` runs ACE-Step 1.5 itself for what ComfyUI cannot do. It works on any file FFmpeg reads. `repaint`, `extend` and `loop` replace only the stretch you name: the rest is copied from the source sample for sample, and `MUSIC-KEPT` measures that on the finished sound. `task=loop` composes music across the seam, which suits a track without a steady bar grid; `audio-music`'s `loop=true` crossfades whole bars and needs no second model. `cover`, `extract`, `lego` and `complete` keep the beat of the source, but how well they hit the asked style or instrument varies: ask for several `takes` and listen. Tasks and parameters: [RECIPES.md](RECIPES.md#audio-music-edit).

## Finishing

Every audio recipe ends with the same step:

1. Trim silence from both ends (below -50 dB) and fade the cut ends by a few milliseconds.
2. Apply one fixed gain to reach `loudness` (voice default -18 LUFS, music -16 LUFS; SFX and processing default `peak`), never passing the `true_peak` ceiling (default -1 dBTP). No compressor or limiter touches the sound. When the ceiling stops the gain early, AUDIO-004 says the file came out quieter.
3. Convert to `sample_rate` (default 44100) and `channels` (default 1, mono), and encode to `format`: `ogg` (default), `wav`, `mp3` or `flac`.

## Editing a finished clip: `assetforge audio`

`assetforge audio` edits a clip that already exists through FFmpeg. It needs no project, writes only the output
you name, and prints one JSON object (codec, sample rate, channels, duration) for the result. The output type
follows the extension: `.ogg` (Vorbis q6, what Godot and Minecraft read), `.opus` (Opus 96 kb/s), `.wav`, `.flac`, `.mp3`, `.m4a`.

| Command | Does |
|---|---|
| `audio info SRC` | Codec, sample rate, channels, duration |
| `audio trim SRC OUT [--pre 0.04] [--threshold -24]` | Cuts the silence before a hit: starts `pre` seconds before the first sample within `threshold` dB of the peak. Generated hits often begin with 0.3-0.6 s of near silence |
| `audio first-event SRC OUT [--fade 0.08]` | Ends a one-shot before a second hit that starts after the main sound died away (the `AUDIO-TAIL` detector); a clip with none is written whole. The JSON names the hit (`tail`) and the cut |
| `audio loop SRC OUT [--fade 2] [--start S] [--end S]` | Seamless loop: the tail crossfades (equal power) into the head. Length = (end - start) - fade |
| `audio muffle SRC OUT [--preset sand\|wall\|underwater]` | As if heard through something. `sand` is a chain that worked on generated lines in a finished project; `wall` and `underwater` are starting points nobody has judged by ear |
| `audio fade SRC OUT [--in S] [--out-fade 1.5]` | Fade in and/or out; a one-shot with a long tail wants about 1.5 s out |

Exit codes: 0 ok, 3 input missing, 4 FFmpeg missing, 6 FFmpeg failed or the request does not fit the clip.

## Working practice

- Gate a voice batch on what Whisper heard, not on the job finishing. A take can be a drone or a loop that Whisper hears as one phrase over and over ("Thank you. Thank you."): AUDIO-ASR fails it and says so, the finished item is marked `usable: false` in `audio.json`, and a batch in which every line fails its transcript fails the job.
- For soft, breathy or muffled delivery, Qwen3-TTS with a voice description and worded lines passed every transcript check where Dia produced drones. Write the sound as words ("mm, closer") rather than as a bare noise.
- Make three sound-effect takes and keep the best CLAP score, then listen once.
- Ask for what should be rare: "distant gulls, occasional" instead of a bare place name, which tends to fill the clip with its most typical sound.
- Many short clips as Opus (`.opus`) at 64-96 kb/s stay small enough to embed as base64.

## Checks

| ID | Meaning |
| --- | --- |
| AUDIO-001 | The file decodes; codec, rate, channels and length |
| AUDIO-002 | It is not silent |
| AUDIO-003 | True peak is under the ceiling; FAIL above -0.1 dBTP (clipping) |
| AUDIO-004 | Integrated loudness is within 1.5 LU of the target; NOT_TESTED for clips too short to measure |
| AUDIO-005 | Edge silence: WARNING above 0.25 s before or 0.6 s after; NOT_TESTED when the clip length is unknown (no ffprobe and no duration from FFmpeg) |
| AUDIO-006 | Sample rate and channels are as requested |
| AUDIO-ASR | Whisper's transcript against the line: PASS from 85% word match, WARNING from 60%, otherwise FAIL. NOT_TESTED for a line with no words. A phrase heard over and over is named as a take with no speech. When every line of a voice batch fails, the job fails |
| AUDIO-CLAP | Sound effects: whether the kind of sound the prompt asks for is among the first three of a fixed list, with the two measurements for a break ([above](#sound-effects)). Music, and prompts without a known kind: CLAP similarity between prompt and sound, PASS from 0.30, WARNING from 0.20, otherwise FAIL. In calibration on 2026-11-13, six MOSS takes scored 0.29 to 0.49 against their own prompts and at most 0.26 (mostly under 0.18) against unrelated ones |
| AUDIO-LENGTH | Music: PASS when the finished take is at least 90% of the asked length (not used for loops) |
| AUDIO-LOOP | Music with `loop=true`: the bars kept and the intro or outro bars left out. WARNING when quiet bars (more than 6 dB under the median bar) sit inside the loop |
| AUDIO-TEMPO | Music: a steady pulse at the tempo asked. WARNING when it is more than `tempo_tolerance` (1 %) off, when there is none near it, or when the accents fit another tempo better; NOT_TESTED when no pulse stands out, only half or double the tempo or the bar is heard, two tempi on one grid fit as well, the take is under 6 s, or numpy is missing. It does not judge the feel or the metre |
| AUDIO-TONES | Music, and any recipe with `notch=true`: steady tones from 9 to 20 kHz, at most 12 Hz wide and 8 dB over the sound around them for most of the track. WARNING lists the clearest. NOT_TESTED for a sound shorter than about 3 s or with a sample rate that ends below 9 kHz. Measured before encoding |
| AUDIO-LYRICS | Music with lyrics: always NOT_TESTED, because the sung words are not checked |
| AUDIO-TAKE | WARNING: the chosen take could not be finished, so the next-best take was used; names the take and why |
| AUDIO-FINISH | FAIL: no take of this item could be finished (all silent after trimming, or refused by FFmpeg). The rest of the batch is still finished; redo this item |
| AUDIO-TAIL | SFX (`tail=warn` or `trim`): WARNING when a second hit starts after the sound fell at least 35 dB under its peak and climbs back at least 15 dB, to within 30 dB of the peak; PASS for one event or after `tail=trim` cut it. Calibrated on 15 finished MOSS takes from one game: it found a stray hit in 5 of the 9 a person shortened by ear (the other 4 have no re-rise after the decay) and flagged none of the 6 kept whole nor any hand-cut file. Ripples inside one sound (a splat, a rumble) do not count |
| AUDIO-LISTEN | NOT_TESTED until someone listened and recorded it with `assetforge review`. `assetforge look` draws the waveform and spectrogram; the MCP `look` tool returns the sound itself with `audio=true` for a model that can hear |

These checks show the file is well-formed, sits at sane levels, and says the words or roughly fits the prompt. They do not show that it sounds good or fits the game. Listen before you ship. A FAIL on AUDIO-ASR usually means the model babbled or swallowed a word: run more takes, or rephrase the line.

## Export

```bat
assetforge.cmd export ASSET --target minecraft --namespace villageprincess
assetforge.cmd export ASSET --target roblox --dry-run
```

- **minecraft**: writes `assets/<namespace>/sounds/<asset>/*.ogg` and `assets/<namespace>/sounds.json`. Numbered files (`greet1`, `greet2`) become variants of one event (`<asset>.greet`), and the game picks one at random. Music and anything over 10 seconds is marked `"stream": true`, so the game streams it from disk instead of loading it whole. Music keeps its stereo. The target accepts Ogg only, and a stereo file gets a WARNING because Minecraft plays stereo without distance falloff.
- **roblox**: accepts `.mp3`, `.ogg`, `.wav` and `.flac` under 20 MB and 7 minutes, at most 48 kHz (Creator Hub, checked 2026-11-13).
- **godot**: accepts WAV, Ogg Vorbis and MP3. Godot suggests WAV for short repeated effects and Ogg for music, speech and long effects.

Engine import stays NOT_TESTED: an export launches no game.

## One audio job on the GPU at a time

`audio-voice`, `audio-sfx` and their Whisper and CLAP checks take a lock on `<audio home>/gpu.lock` before the worker starts, so two AssetForge audio jobs never share the GPU: the second one waits (it prints `waiting for the GPU` once, or with `--json` records the wait in the `GPU-TENANTS` check so stderr stays empty) and starts when the first ends. The lock is an operating-system file lock, so it is released when its holder exits or is killed. `ASSETFORGE_AUDIO_GPU_WAIT` sets how many seconds a job waits (default 14400, four hours); `0` fails at once with `GPU busy`. ComfyUI renders that AssetForge starts (`audio-music`, `comfy-3d`, `comfy-workflow`) queue on the same lock; other programs on the GPU do not. Once the lock is held, the job reads the card (`nvidia-smi`) and records a `GPU-TENANTS` check naming other heavy programs on it; it is a WARNING when the card is busy or short on memory, and `ASSETFORGE_GPU_PREFLIGHT=0` turns the reading off.

## Stalls and short memory

A model that runs out of VRAM can fall back to shared system memory and slow to a crawl instead of failing. So before MOSS starts, AssetForge waits until another program has given back enough GPU memory, for at most `ASSETFORGE_GPU_MEMORY_WAIT` seconds (default 300; `0` does not wait). If less than `ASSETFORGE_AUDIO_MIN_FREE_MIB` (default 6000; `0` turns the check off) is free by then, the job fails before it loads anything and names the programs on the card. It never closes one of them. Windows does not say how much each program holds, so the message names candidates. Without `nvidia-smi`, or with `ASSETFORGE_GPU_PREFLIGHT=0`, the job starts without waiting. The worker then:


- checks free VRAM before loading MOSS (it wants about 10.5 GB). Below that it records an `AUDIO-VRAM` WARNING naming the shortfall;
- runs a watchdog: each stage (model load, each take, scoring) has a time limit, and a stage with no progress past it ends the worker with exit 3 and `stalled` (stage, seconds) plus the free VRAM in `result.json`; the error names the programs on the card, since one that starts later can take the memory in the middle of a batch. Takes saved so far stay saved. `ASSETFORGE_AUDIO_STALL_SECONDS` overrides every limit (`0` turns the watchdog off).

The worker records each take in `result.json` as soon as it is written. If a batch dies part-way (out of memory, killed, timed out), the error says how many takes were saved and where, and `assetforge run audio-process --input <that folder>` finishes them without generating again.

Within one run, a line whose text repeats an earlier line gets its own seeds, so four lines with the same prompt are four different sounds rather than four copies. Lines that do not repeat keep the seeds they had before 0.9.1.

## Known limits

- Genre coverage of the `aio` turbo variant is uneven. In testing on 2026-11-14, tavern folk scored CLAP 0.36 to 0.44 and EDM 0.34. Four takes for "boss battle music, epic orchestra, fast drums, choir" scored only 0.10 to 0.15, and they matched folk tags better than their own, so `AUDIO-CLAP` failed them. The tags reached the model intact. For orchestral music, try the `xl-sft` variant (install its weights in comfy-forge) or plainer tags, and listen.
- Short tracks often stop early: three 20 s requests ended at 14.4 to 18.4 s. Ask for a few seconds more than you need, or use `loop=true`.
- A loop's crossfade is equal-power, which suits two different bars of music. Nobody listened to the seams, so check a loop by ear before shipping it.
- MOSS-SoundEffect v2 runs eagerly. Upstream compiles its sampler with `torch.compile` and CUDA graphs, which PyTorch does not support on Python 3.14 and which need Triton, absent on Windows. The worker turns both off and stores the DiT weights in bf16 so the 30-second window fits in about 10 GB of VRAM. Generation is slower than upstream's published numbers.
- Dia sometimes keeps talking after the line ends, or turns a short gasp into repeated sounds. In testing this happened without a reference voice. With the Qwen-designed reference, both test lines passed at a 100% word match. The transcript check catches the worst cases, and more takes help.
- Whisper can hallucinate on nonverbal-only audio. Lines with no words are not scored on words.

## Alternatives considered (2026-11-13)

- **Dia2 (1B/2B, Apache-2.0)**: streaming successor to Dia, English only. Its voices vary per generation without a prefix, and its CLI and server are still listed as upcoming. Dia 1.6B in transformers was kept.
- **Chatterbox (MIT)**: good cloning, but every output carries Resemble's PerTh watermark. Qwen3-TTS covers cloning without one and adds voice design.
- **MOSS-TTS family (8B, Apache-2.0)**: strong, but 8B models are heavy for one GPU next to a game. Only its 1.3B sound-effect model is used.
- **Stable Audio Open / Stable Audio 3.0 SFX**: Stability AI Community licence, free only under a revenue threshold. MOSS-SoundEffect v2 (Apache-2.0) was chosen.
- **soundbox**: a desktop app wrapping many audio models, with an MCP server. It was not adopted: the Windows installer is unsigned, the local API has no authentication, and the project is young. Recheck if it ships signed releases.
