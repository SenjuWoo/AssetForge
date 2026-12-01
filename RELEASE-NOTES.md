# AssetForge 0.9.6 — audio runtimes share one PyTorch; cached models stay offline

The audio runtimes keep one copy of PyTorch and CUDA on disk instead of three, and a model that is already cached is never downloaded again.

## Changed

- `audio-setup` runs uv with `UV_LINK_MODE=hardlink`. When uv's cache is on another volume than the audio home, setup gives uv a cache inside the audio home, so the speech, sfx and kokoro runtimes share one copy of their identical PyTorch and CUDA wheels instead of three copies. Any identical runtime files still left as separate copies after setup are linked.
- New `audio-setup --link` turns byte-identical files in an existing install into hardlinks to one copy, in place, with no reinstall and no download. This covers both the runtimes and the model cache.
- `audio-setup --list` shows the size on disk next to the larger total that counts each hardlink again.
- Audio jobs whose models are all cached run offline and use the cached revision. Before, every load asked Hugging Face for the latest revision, and a model repository that changed even its README made the next run download the whole model again. A file the cache lacks is fetched by one online retry.

## Verified

Windows 11, RTX 4080 SUPER, Python 3.14, uv 0.13.5:

- Runtimes: 14.39 GiB counting every hardlink, 5.47 GiB on disk. PyTorch's `torch_cuda.dll` is one file shared by all three runtimes.
- The audio home went from 43.74 GiB to 33.28 GiB on disk after `audio-setup --link`, with nothing downloaded. That includes 10.46 GiB from a second MOSS-SoundEffect snapshot whose weights were identical to the cached one, and 0.66 GiB from a speech tokenizer and other files shared by two Qwen3-TTS models.
- `audio-setup` rebuilt and smoke-tested all three runtimes on the GPU, and they stayed linked.
- Real runs from the cache changed no file in the model cache:
  - Kokoro voice line: 26 s.
  - MOSS sound effect: 72 s, against 176 s when the run went online first.
  - Qwen3-TTS designed voice: 81 s, Whisper 100% word match.
  - Dia line: 41 s.
- The full local suite passes.

## Not verified

Setting up on a machine whose uv cache is on a different drive from the audio home was tested with a simulated volume check, not on a second physical drive.
