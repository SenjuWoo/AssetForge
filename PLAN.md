# Plan

Open work only. Shipped rows live in `CHANGELOG.md` and git history.

## 0.18.0 - owner audit (2026-12-08)

Goal: audit every module against current primary sources, fix what is broken or fragile, fill the open
gaps (masked-edit lesson, Kimodo env lesson, PLAN M5 motion-retarget), and ship through the release path.
Baseline @ `9650b12`: 591 tests OK / 2 skipped in 468 s; `verify` 1.6 s, failures []; `--version` 0.15 s,
`doctor` 0.44 s, `verify --quick` 0.62 s; import `assetforge.cli` 16.5 ms.

Ranked: broken first (wrong result a user gets), then fragile, then features, then hygiene.

| ID | Task | Status | Depends on | Verify | Evidence |
| --- | --- | --- | --- | --- | --- |
| A1 | Child interpreters inherit PYTHONPATH/PYTHONHOME/VIRTUAL_ENV: `util.child_env` (None removes a variable, `isolate_python`), Kimodo runs `-I` + isolated + cwd=out, GIMP/ComfyUI/SwarmUI children isolated | pending | - | cmd:python -m unittest discover -s tests -p "test_audit_0180.py" | - |
| A2 | Kimodo child cannot see the token/weights detection counted: pass HF_TOKEN_PATH and HF_HUB_CACHE, drop an incomplete TEXT_ENCODERS_DIR | pending | A1 | cmd:python -m unittest discover -s tests -p "test_audit_0180.py" | - |
| A3 | image-lattice inverse diverges above amount ~50 (fixed-point step): Newton step to tolerance, residual in report, clamped-end `t` fix | pending | - | cmd:python -m unittest discover -s tests -p "test_lattice.py" | - |
| A4 | Jiggle chest drivers lose a side (`Breast_L/R`, Daz `lPectoral/rPectoral` share bucket C), VRM `J_Sec_*_Bust*` unmatched | pending | - | cmd:python -m unittest discover -s tests -p "test_jiggle.py" | - |
| A5 | LATTICE-2D evidence: extent ignores alpha (cut-out sprites read wrong), passes on any change in either direction | pending | A3 | cmd:python -m unittest discover -s tests -p "test_lattice.py" | - |
| A6 | image-edit mask controls: `mask_falloff`, `mask_feather`, `mask_center` (no band collapse), `protect` input, paste-back, measured inside/outside/protected diffs (EDIT-OUTSIDE, EDIT-PROTECT); docs claim fixed; closes lesson 20261207-002009 | pending | - | cmd:python -m unittest discover -s tests -p "test_comfy_forge.py" | - |
| A7 | Install.ps1 `-WithImages` installs no numpy and lets the venv borrow system Pillow; `-Uninstall` deletes MCP venvs other installers put in `.tools` | pending | - | cmd:CI installer job (images owned by .venv, .tools gone) | - |
| A8 | `audio-setup`/`motion-setup --json` print progress to stderr on success (contract: stderr empty) | pending | - | cmd:python -m unittest discover -s tests -p "test_audit_0180.py" | - |
| A9 | Video: boomerang plays frame 0 twice; timecode decode wrong past ~3,440 frames; fps `0/0` exits 6; crf 0 or >51 accepted then fails | pending | - | cmd:python -m unittest discover -s tests -p "test_video.py" | - |
| A10 | `convert_image`: CMYK to PNG fails; palette pictures resized with NEAREST | pending | - | cmd:python -m unittest discover -s tests -p "test_images.py" | - |
| A11 | Audio batch line names differing only by case overwrite each other on NTFS | pending | - | cmd:python -m unittest discover -s tests -p "test_audio.py" | - |
| A12 | `capabilities` lists 0.9-era recipes (no image-edit/lattice/jiggle/motion/gimp, gimp-mcp still PLANNED); README says 31 recipes | pending | N1 | cmd:assetforge capabilities --json | - |
| F1 | GIMP/ComfyUI/SwarmUI join the kill-on-close job after they start (`popen_in_job` exists for this race) | pending | A1 | cmd:python -m unittest discover -s tests -p "test_2d_recipes.py" | - |
| F2 | cmd.exe shim passes `=` and `,` bare: `--port=8080` reaches a .bat as two arguments | pending | - | cmd:python -m unittest discover -s tests -p "test_audit_0180.py" | - |
| F3 | Failed `motion-setup` re-run leaves the old ready marker | pending | - | cmd:python -m unittest discover -s tests -p "test_audit_0180.py" | - |
| F4 | Owner search: 400-dir cap shared by all roots (later roots never searched), nested roots walked twice, one walk per provider | pending | - | cmd:python -m unittest discover -s tests -p "test_providers.py" | - |
| F5 | A set but dead COMFYUI_URL silently falls back to local ports | pending | - | cmd:python -m unittest discover -s tests -p "test_audit_regressions.py" | - |
| F6 | A slow GIMP reply is reported as "not reachable, open GIMP" | pending | - | cmd:python -m unittest discover -s tests -p "test_gimp.py" | - |
| F7 | Every image job starts PowerShell for the comfy interpreter, twice on fallback (~0.4 s each) | pending | - | cmd:python -m unittest discover -s tests -p "test_audit_0180.py" | - |
| F8 | `blenderskills.revision` follows GIT_DIR from a hook | pending | - | cmd:python -m unittest discover -s tests -p "test_audit_0180.py" | - |
| F9 | GLB repair replaces without the Windows retry; GLB-011 extension list predates 2026 ratifications | pending | - | cmd:python -m unittest discover -s tests -p "test_glb.py" | - |
| F10 | Blender scripts: preview EEVEE id hard-coded (fails on 4.2-4.5), Grease-Pencil-only .blend has no bounds, previews leave the user's World changed, jiggle rescales non-deform vertex groups | pending | - | cmd:python -m unittest discover -s tests -p "test_lattice.py" (Blender) | - |
| F11 | audioedit/video `_run` bypass `util.run` (no job object, no kill-tree); three `ffprobe_for` contracts | pending | A1 | cmd:python -m unittest discover -s tests | - |
| F12 | TEX-NORMAL blue check cannot fail; AUDIO-005 silent without ffprobe | pending | - | cmd:python -m unittest discover -s tests -p "test_texture.py" | - |
| N1 | `motion-retarget` recipe (old M5): BVH onto a GLB/.blend armature via Blender + blender-skills `retarget.run`, baked action, GLB export, GLB-013, preview, RETARGET-VISUAL gate | pending | - | cmd:assetforge run motion-retarget (real BVH onto a rig) | - |
| N2 | `probe` routes: image-edit, image-finish, video files, skinned GLB -> jiggle/lattice/retarget, BVH -> retarget | pending | N1 | cmd:python -m unittest discover -s tests -p "test_rig_materials_probe.py" | - |
| N3 | `verify` smokes for image-cutout, image-finish, image-lattice | pending | - | cmd:assetforge verify --json | - |
| H1 | Tests leak TemporaryDirectory objects (ResourceWarning noise in every run) | pending | - | cmd:python -W error::ResourceWarning -m unittest discover -s tests | - |
| H2 | STATE.md/PLAN.md current truth only; lessons folded and closed; owner lessons for findings | pending | all | file:STATE.md | - |
| R1 | 0.18.0: version mirrors, CHANGELOG, docs, QUALITY.md, verifier, push, CI on SHA, alerts, tag, release asset bytes + attestation, zip install + doctor | pending | all | cmd:python -m unittest discover -s tests | - |

### Decisions

Findings with locations (pre-fix line numbers @ `9650b12`):

- A1 `util.py:246` merged `os.environ` with no way to remove a key; `motion.py:247,287,370` ran the
  Kimodo interpreter without `-I`; `gimp.py:185` (GIMP 3 bundled Python has no `._pth`), `comfybackend.py:194,277`.
  Repro: foreign PYTHONPATH -> `ImportError` in the child. Blender ignores PYTHONPATH by default; AssetForge's
  own `sys.executable` children keep the environment on purpose.
- A2 `motion.py:100-143` detection reads `~/.cache/huggingface/{token,hub}`, `motion.py:356` forces
  `HF_HOME=<motion home>/hf` on the child (huggingface_hub then reads only `HF_HOME/token`, `HF_HOME/hub`).
- A3 `lattice.py:278-284,397-400`: residual 1.3 px @ amount 50, 49 px @ 90, 559 px @ 150 (numpy path).
- A4 `data/blender/jiggle.py:150-164,433`; `lattice.py:592` patterns lack `bust`.
- A5 `lattice.py:453-466` keys on corner RGB; `runner.py:2289` passes on any width change.
- A6 `runner.py:909` passed neither falloff nor centre; `lattice.py:511` set every band's cy to the centre.
  Lesson measured feature drift at the feather (belly_button 13.9). Paste-back makes untouched pixels
  byte-exact; protect is multiplied in so keep wins.
- A7 `Install.ps1:117` Pillow only; venv is `--system-site-packages`, so pip was satisfied by system copies.
- A9 `video.py:129` (19 frames for 10, seamless is 18), `video.py:181-182,285-291` (1/(16*215) resolution),
  `video.py:78`, `cli.py:518`.
- F4 measured on this PC: old walk 400 dirs, 0.08 s warm, never reached the last roots; new walk 877 dirs
  (complete to depth 3), 0.32-0.35 s warm, four lookups in one sweep share it (0.52 s for four misses).
- F5 changes an earlier decision (dead COMFYUI_URL fell back): a set variable is a decision, as for every
  executable variable.
- Kept: Blender children inherit the environment (Blender needs `--python-use-system-env` to read it).
